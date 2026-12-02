from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import err
from app.models.document import Document, DocumentCategory, DocumentVersion
from app.models.structure import StructureNode
from app.schemas.common import MessageOut, Page
from app.schemas.migration import MigrationOut, MigrationPreviewIn, MigrationRunIn
from app.schemas.document import (
    BatchIds, CategoryIn, CategoryOut, CopyIn, DocumentCreate, DocumentDetail,
    DocumentOut, DocumentSaveIn, DocumentVersionOut, MoveIn, ValidateOut,
)
from app.services import document_service, migration_service, xlsx_service
from app.services.permission import (
    check_project_access, check_project_writable, get_document_access,
)

router = APIRouter(tags=["资料编制"])


def _out(d: Document) -> DocumentOut:
    return DocumentOut.model_validate(d)


# ---------- 资料目录 ----------
@router.get("/projects/{project_id}/categories", response_model=list[CategoryOut], summary="资料目录树")
def list_categories(project_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    check_project_access(db, user, project_id)
    return document_service.build_category_tree(db, project_id)


@router.post("/projects/{project_id}/categories", response_model=CategoryOut, status_code=201, summary="新建目录")
def create_category(project_id: str, payload: CategoryIn, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    if payload.parent_id:
        p = db.get(DocumentCategory, payload.parent_id)
        if not p or p.project_id != project_id:
            err(400, "INVALID_PARENT", "父目录不属于该项目")
    c = DocumentCategory(project_id=project_id, **payload.model_dump())
    db.add(c)
    record_audit(db, request, "category.create", "category", c.id, project_id, {"name": c.name})
    db.commit()
    db.refresh(c)
    return CategoryOut.model_validate(c)


@router.patch("/categories/{category_id}", response_model=CategoryOut, summary="修改目录")
def update_category(category_id: str, payload: CategoryIn, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    c = db.get(DocumentCategory, category_id)
    if not c:
        err(404, "CATEGORY_NOT_FOUND", "目录不存在")
    project = check_project_access(db, user, c.project_id, "editor")
    check_project_writable(project, user)
    data = payload.model_dump(exclude_unset=True)
    if data.get("parent_id") == category_id:
        err(400, "INVALID_PARENT", "目录不能以自身为父级")
    if data.get("parent_id"):
        p = db.get(DocumentCategory, data["parent_id"])
        if not p or p.project_id != c.project_id:
            err(400, "INVALID_PARENT", "父目录不属于该项目")
    for k, v in data.items():
        setattr(c, k, v)
    db.add(c)
    record_audit(db, request, "category.update", "category", c.id, c.project_id,
                 {"changed_fields": list(data.keys())})
    db.commit()
    db.refresh(c)
    return CategoryOut.model_validate(c)


@router.delete("/categories/{category_id}", response_model=MessageOut, summary="删除目录")
def delete_category(category_id: str, request: Request, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    c = db.get(DocumentCategory, category_id)
    if not c:
        err(404, "CATEGORY_NOT_FOUND", "目录不存在")
    project = check_project_access(db, user, c.project_id, "editor")
    check_project_writable(project, user)
    count = db.execute(select(func.count(Document.id)).where(Document.category_id == c.id)).scalar_one()
    children = db.execute(select(func.count(DocumentCategory.id)).where(DocumentCategory.parent_id == c.id)).scalar_one()
    if count or children:
        err(409, "CATEGORY_NOT_EMPTY", "目录非空或存在子目录，请先处理")
    record_audit(db, request, "category.delete", "category", c.id, c.project_id, {"name": c.name})
    db.delete(c)
    db.commit()
    return MessageOut(message="目录已删除")


# ---------- 资料 ----------
@router.get("/projects/{project_id}/documents", response_model=Page[DocumentOut], summary="资料列表")
def list_documents(
    project_id: str,
    category_id: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1, page_size: int = 20,
    db: Session = Depends(get_db), user=Depends(get_current_user),
):
    check_project_access(db, user, project_id)
    q = select(Document).where(Document.project_id == project_id)
    if category_id:
        q = q.where(Document.category_id == category_id)
    if status:
        q = q.where(Document.status == status)
    if search:
        q = q.where(or_(Document.title.like(f"%{search}%"), Document.code.like(f"%{search}%")))
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.order_by(Document.updated_at.desc()).offset((page-1)*page_size).limit(page_size)).scalars().all()
    return Page(items=[_out(d) for d in rows], total=total, page=page, page_size=page_size,
                pages=(total+page_size-1)//page_size)


@router.post("/projects/{project_id}/documents", response_model=DocumentOut, status_code=201, summary="创建资料")
def create_document(project_id: str, payload: DocumentCreate, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = check_project_access(db, user, project_id, "editor")
    doc, _ = document_service.create_document(db, user, project, payload, request)
    return _out(doc)


@router.get("/documents/{document_id}", response_model=DocumentDetail, summary="资料详情（结构化数据）")
def get_document(document_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id)
    return document_service.get_document_detail(db, doc)


@router.patch("/documents/{document_id}", response_model=DocumentOut, summary="修改资料属性/完成状态")
def patch_document(document_id: str, payload: dict, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.services.permission import check_project_writable
    doc, project = get_document_access(db, user, document_id, "editor")
    check_project_writable(project, user)
    # 与 save_document 相同的行锁：可选版本检查 + 更新必须在同一临界区，
    # 否则两个并发 PATCH 可能同时通过检查并互相覆盖。
    locked = db.execute(
        select(Document).where(Document.id == doc.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if locked is not None:
        doc = locked
    # 可选乐观锁：状态/属性更新传入当前 version 时，过期请求返回 409 而不是静默覆盖。
    expected = payload.get("version")
    if expected is not None:
        try:
            expected_version = int(expected)
        except (TypeError, ValueError):
            err(422, "INVALID_VERSION", "version 必须为整数")
        if expected_version != doc.version:
            from app.core import metrics
            metrics.inc("document_patch_conflicts_total")
            err(409, "VERSION_CONFLICT", "资料已被其他操作修改，请刷新后重试", {
                "conflict_type": "stale_version",
                "client_version": expected_version,
                "server_version": doc.version,
                "server_updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
                "document": {"title": doc.title, "code": doc.code, "status": doc.status},
            })
    allowed = {"title", "code", "status", "structure_node_id"}
    for k, v in payload.items():
        if k in allowed:
            if k == "status" and v not in {"draft", "editing", "completed", "archived"}:
                err(422, "INVALID_STATUS", "无效的资料状态")
            if k == "structure_node_id" and v:
                node = db.get(StructureNode, v)
                if not node or node.project_id != doc.project_id:
                    err(400, "INVALID_STRUCTURE_NODE", "结构节点不属于该项目")
            setattr(doc, k, v)
    doc.updated_by = user.id
    doc.version += 1
    db.add(doc)
    db.add(DocumentVersion(
        document_id=doc.id, version=doc.version, data={}, cells={}, computed={},
        template_version_id=doc.template_version_id, reason="修改资料属性",
        change_summary=str(payload), created_by=user.id,
    ))
    record_audit(db, request, "document.update", "document", doc.id, doc.project_id,
                 {"fields": [k for k in payload if k in allowed]})
    db.commit()
    db.refresh(doc)
    return _out(doc)


@router.delete("/documents/{document_id}", response_model=MessageOut, summary="删除资料")
def delete_document(document_id: str, request: Request, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id, "editor")
    document_service.delete_document(db, user, doc, request)
    return MessageOut(message="资料已删除")


@router.post("/documents/{document_id}/save", summary="保存资料（乐观锁 + 版本）")
def save_document(document_id: str, payload: DocumentSaveIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id, "editor")
    new_doc, created = document_service.save_document(db, user, doc, payload, request)
    return {"document": _out(new_doc), "created_new_version": created, "message": "保存成功"}


@router.post("/documents/{document_id}/validate", response_model=ValidateOut, summary="校验资料必填项与规则")
def validate_document(document_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id)
    return document_service.validate_document(db, doc)


@router.post("/documents/{document_id}/migrations/preview", summary="模板升级迁移预览（只读）")
def preview_migration(document_id: str, payload: MigrationPreviewIn,
                      db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id, "editor")
    return migration_service.preview(db, user, doc, payload.target_template_version_id, payload.mapping)


@router.post("/documents/{document_id}/migrations", response_model=MigrationOut, summary="执行模板升级迁移")
def run_migration(document_id: str, payload: MigrationRunIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, project = get_document_access(db, user, document_id, "editor")
    check_project_writable(project, user)
    return migration_service.run(db, user, doc, payload.target_template_version_id,
                                 payload.mapping, payload.expected_version,
                                 payload.reason, request)


@router.get("/documents/{document_id}/migrations", response_model=list[MigrationOut], summary="资料迁移记录")
def list_migrations(document_id: str, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id)
    return migration_service.list_migrations(db, doc)


@router.get("/documents/{document_id}/versions", response_model=list[DocumentVersionOut], summary="版本列表")
def list_versions(document_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id)
    return [DocumentVersionOut.model_validate(v) for v in document_service.list_versions(db, doc)]


@router.post("/documents/{document_id}/restore/{version_id}", response_model=DocumentOut, summary="恢复历史版本")
def restore_version(document_id: str, version_id: str, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id, "editor")
    new_doc = document_service.restore_version(db, user, doc, version_id, request)
    return _out(new_doc)


@router.post("/documents/{document_id}/copy", response_model=DocumentOut, status_code=201, summary="复制资料")
def copy_document(document_id: str, payload: CopyIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id, "editor")
    if payload.target_project_id:
        target = check_project_access(db, user, payload.target_project_id, "editor")
        check_project_writable(target, user)
    new_doc = document_service.copy_document(db, user, doc, payload, request)
    return _out(new_doc)


@router.post("/documents/{document_id}/move", response_model=DocumentOut, summary="移动资料")
def move_document(document_id: str, payload: MoveIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id, "editor")
    new_doc = document_service.move_document(db, user, doc, payload, request)
    return _out(new_doc)


@router.post("/documents/batch", response_model=MessageOut, summary="批量操作")
def batch_documents(payload: BatchIds, request: Request, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    docs = db.execute(select(Document).where(Document.id.in_(payload.document_ids))).scalars().all()
    if len(docs) != len(set(payload.document_ids)):
        err(404, "DOCUMENT_NOT_FOUND", "部分资料不存在")
    project_ids = {d.project_id for d in docs}
    for pid in project_ids:
        project = check_project_access(db, user, pid, "editor")
        check_project_writable(project, user)
    for d in docs:
        if payload.target_category_id:
            c = db.get(DocumentCategory, payload.target_category_id)
            if not c or c.project_id != d.project_id:
                err(400, "INVALID_CATEGORY", "目标目录不属于资料所在项目")
            d.category_id = payload.target_category_id
        if payload.status:
            if payload.status not in {"draft", "editing", "completed", "archived"}:
                err(422, "INVALID_STATUS", "无效状态")
            d.status = payload.status
        d.updated_by = user.id
        db.add(d)
    record_audit(db, request, "document.batch", "document", "", summary={
        "count": len(docs), "status": payload.status, "category": payload.target_category_id})
    db.commit()
    return MessageOut(message=f"已处理 {len(docs)} 份资料")


@router.post("/documents/import/preview", summary="Excel 导入预览（不落库）")
def preview_import(file: UploadFile = File(...), db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    content = file.file.read()
    return xlsx_service.parse_workbook(content, file.filename or "")


@router.post("/documents/import/xlsx", response_model=DocumentOut, status_code=201, summary="确认导入 Excel 生成资料")
def import_xlsx(
    file: UploadFile = File(...),
    project_id: str = Form(...),
    template_version_id: str = Form(...),
    title: str = Form(...),
    category_id: Optional[str] = Form(None),
    rows: int = Form(...), cols: int = Form(...),
    request: Request = None,
    db: Session = Depends(get_db), user=Depends(get_current_user),
):
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    content = file.file.read()
    parsed = xlsx_service.parse_workbook(content, file.filename or "")
    sheet = parsed["sheets"][0] if parsed["sheets"] else {"cells": {}, "merged_cells": []}
    from app.schemas.document import ImportConfirm
    payload = ImportConfirm(
        project_id=project_id, category_id=category_id,
        template_version_id=template_version_id, title=title,
        cells=sheet["cells"], merged_cells=sheet["merged_cells"],
        rows=min(rows, sheet.get("rows", rows)), cols=min(cols, sheet.get("cols", cols)),
    )
    doc = xlsx_service.import_to_document(db, user, project, payload, request)
    return _out(doc)
