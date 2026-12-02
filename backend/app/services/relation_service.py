"""v2.0 P3：资料业务关联服务。

关联以「源资料 → 目标资料」表达；`relation_code` 与历史 `relation_type` 同步写入，
保证旧数据（复制资料写入的 `copy`）继续可读。
"""
from fastapi import Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.errors import err
from app.models.document import (
    ORDERED_RELATION_CODES, RELATION_CODES, Document, DocumentRelation,
)
from app.models.user import User
from app.services.permission import check_project_access, check_project_writable


def _get_document(db: Session, user: User, document_id: str, min_role: str = "viewer"):
    doc = db.get(Document, document_id)
    if not doc:
        err(404, "DOCUMENT_NOT_FOUND", "资料不存在")
    project = check_project_access(db, user, doc.project_id, min_role)
    return doc, project


def _document_brief(doc: Document) -> dict:
    return {
        "id": doc.id,
        "title": doc.title,
        "status": doc.status,
        "category_id": doc.category_id,
        "structure_node_id": doc.structure_node_id,
        "plan_item_id": doc.plan_item_id,
    }


def _relation_out(row: DocumentRelation, other: Document | None) -> dict:
    return {
        "id": row.id,
        "from_document_id": row.from_document_id,
        "to_document_id": row.to_document_id,
        "relation_type": row.relation_type,
        "relation_code": row.relation_code or row.relation_type,
        "required": bool(row.required),
        "meta": row.meta or {},
        "created_by": row.created_by,
        "document": _document_brief(other) if other else None,
    }


def list_relations(db: Session, user: User, document_id: str) -> dict:
    doc, _ = _get_document(db, user, document_id)
    rows = list(db.execute(
        select(DocumentRelation).where(
            or_(DocumentRelation.from_document_id == doc.id,
                DocumentRelation.to_document_id == doc.id)
        ).order_by(DocumentRelation.created_at)
    ).scalars().all())
    other_ids = {r.to_document_id if r.from_document_id == doc.id else r.from_document_id
                 for r in rows}
    others = {}
    if other_ids:
        others = {
            d.id: d for d in db.execute(
                select(Document).where(Document.id.in_(other_ids))).scalars().all()
        }
    outgoing, incoming = [], []
    for row in rows:
        if row.from_document_id == doc.id:
            outgoing.append(_relation_out(row, others.get(row.to_document_id)))
        else:
            incoming.append(_relation_out(row, others.get(row.from_document_id)))
    return {"document_id": doc.id, "outgoing": outgoing, "incoming": incoming}


def _reaches(db: Session, start_id: str, target_id: str, code: str) -> bool:
    """沿同 relation_code 的有向边做 BFS，判断 start 是否可达 target。"""
    seen = {start_id}
    queue = [start_id]
    while queue:
        current = queue.pop()
        if current == target_id:
            return True
        rows = db.execute(
            select(DocumentRelation.to_document_id).where(
                DocumentRelation.from_document_id == current,
                DocumentRelation.relation_code == code,
            )
        ).scalars().all()
        for nxt in rows:
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return False


def add_relation(db: Session, user: User, request: Request, document_id: str, payload) -> dict:
    doc, project = _get_document(db, user, document_id, "editor")
    check_project_writable(project, user)
    if payload.relation_code not in RELATION_CODES:
        err(422, "INVALID_RELATION_CODE", "非法的关联类型")
    if payload.target_id == doc.id:
        err(400, "RELATION_SELF", "资料不能关联自身")

    target = db.get(Document, payload.target_id)
    if not target or target.project_id != doc.project_id:
        # 跨项目/不存在统一 404，避免泄露其他租户的资料是否存在
        err(404, "DOCUMENT_NOT_FOUND", "资料不存在")

    exists = db.execute(
        select(DocumentRelation.id).where(
            DocumentRelation.from_document_id == doc.id,
            DocumentRelation.to_document_id == target.id,
            DocumentRelation.relation_code == payload.relation_code,
        )
    ).first()
    if exists:
        err(409, "RELATION_EXISTS", "该关联已存在")

    if payload.relation_code in ORDERED_RELATION_CODES and _reaches(
            db, target.id, doc.id, payload.relation_code):
        err(409, "RELATION_CYCLE", "该关联会形成循环的前后置关系")

    row = DocumentRelation(
        from_document_id=doc.id,
        to_document_id=target.id,
        relation_type=payload.relation_code,
        relation_code=payload.relation_code,
        required=bool(payload.required),
        meta=payload.meta or {},
        created_by=user.id,
    )
    db.add(row)
    db.flush()
    record_audit(db, request, "document.relation.create", "document_relation", row.id,
                 doc.project_id, {"from": doc.id, "to": target.id,
                                  "code": payload.relation_code,
                                  "required": bool(payload.required)})
    db.commit()
    db.refresh(row)
    return _relation_out(row, target)


def remove_relation(db: Session, user: User, request: Request, document_id: str,
                    relation_id: str) -> None:
    doc, project = _get_document(db, user, document_id, "editor")
    check_project_writable(project, user)
    row = db.get(DocumentRelation, relation_id)
    if not row or row.from_document_id != doc.id:
        err(404, "RELATION_NOT_FOUND", "关联不存在")
    record_audit(db, request, "document.relation.delete", "document_relation", row.id,
                 doc.project_id, {"from": row.from_document_id, "to": row.to_document_id,
                                  "code": row.relation_code})
    db.delete(row)
    db.commit()


def relation_map(db: Session, user: User, project_id: str) -> dict:
    check_project_access(db, user, project_id)
    docs = list(db.execute(
        select(Document).where(Document.project_id == project_id)
        .order_by(Document.created_at)
    ).scalars().all())
    by_id = {d.id: d for d in docs}
    rows = list(db.execute(
        select(DocumentRelation).where(
            DocumentRelation.from_document_id.in_(by_id.keys()),
            DocumentRelation.to_document_id.in_(by_id.keys()),
        )
    ).scalars().all()) if by_id else []
    return {
        "project_id": project_id,
        "nodes": [
            {
                "id": d.id, "title": d.title, "status": d.status,
                "category_id": d.category_id,
                "structure_node_id": d.structure_node_id,
                "plan_item_id": d.plan_item_id,
            } for d in docs
        ],
        "edges": [
            {
                "id": r.id, "source": r.from_document_id, "target": r.to_document_id,
                "relation_code": r.relation_code or r.relation_type,
                "required": bool(r.required),
            } for r in rows
        ],
    }
