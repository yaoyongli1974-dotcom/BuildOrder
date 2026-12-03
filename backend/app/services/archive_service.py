"""v2.0 P5：竣工组卷与交付。

关键约束（与 doc 10/11 一致）：
1. 卷内条目锁定的是**资料版本**（`document_version_id` + `version_snapshot`），
   资料后续再编辑不改变已归档卷的内容；
2. 只有通过审核（`approved`）或已归档（`archived`）的资料可以进卷；
3. 档号在项目内唯一，避免一个工程出现两个同号案卷条目；
4. 卷状态单向：draft → locked → handed_over；移交后只读，任何变更 409。
"""
import csv
import io
import json
import zipfile
from datetime import datetime, timezone
from typing import Optional

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.errors import err
from app.models.archive import VOLUME_CATEGORIES, ArchiveItem, ArchiveVolume
from app.models.archive_catalog import ArchiveCatalogItem
from app.models.document import Document, DocumentVersion
from app.models.user import User
from app.services.permission import check_project_access, check_project_writable

ARCHIVABLE_STATUSES = ("approved", "archived")


def _volume(db: Session, user: User, volume_id: str, min_role: str = "viewer") -> tuple[ArchiveVolume, object]:
    row = db.get(ArchiveVolume, volume_id)
    if not row:
        err(404, "ARCHIVE_VOLUME_NOT_FOUND", "案卷不存在")
    project = check_project_access(db, user, row.project_id, min_role)
    return row, project


def _ensure_mutable(row: ArchiveVolume, project, user) -> None:
    check_project_writable(project, user)
    if row.status == "handed_over":
        err(409, "VOLUME_HANDED_OVER", "案卷已移交，不能再修改")


def _draft_only(row: ArchiveVolume, project, user) -> None:
    _ensure_mutable(row, project, user)
    if row.status != "draft":
        err(409, "VOLUME_LOCKED", "案卷已锁定，需先解锁才能修改")


def _items(db: Session, volume_id: str) -> list[ArchiveItem]:
    return list(db.execute(
        select(ArchiveItem).where(ArchiveItem.volume_id == volume_id)
        .order_by(ArchiveItem.order_no, ArchiveItem.created_at)
    ).scalars().all())


def _item_out(row: ArchiveItem, docs: dict) -> dict:
    doc = docs.get(row.document_id)
    return {
        "id": row.id, "volume_id": row.volume_id, "document_id": row.document_id,
        "document_version_id": row.document_version_id, "order_no": row.order_no,
        "archive_code": row.archive_code, "title_snapshot": row.title_snapshot,
        "version_snapshot": row.version_snapshot, "note": row.note,
        "document_status": doc.status if doc else "",
        "catalog_item_id": row.catalog_item_id, "created_at": row.created_at,
    }


def _volume_out(row: ArchiveVolume, item_count: int) -> dict:
    return {
        "id": row.id, "project_id": row.project_id, "volume_no": row.volume_no,
        "title": row.title, "category": row.category, "status": row.status,
        "handover_to": row.handover_to, "handover_at": row.handover_at,
        "handover_evidence": row.handover_evidence or {}, "remark": row.remark,
        "item_count": item_count, "created_at": row.created_at,
    }


def _next_volume_no(db: Session, project_id: str) -> str:
    count = db.execute(
        select(func.count(ArchiveVolume.id)).where(ArchiveVolume.project_id == project_id)
    ).scalar() or 0
    seq = int(count) + 1
    while True:
        code = f"VOL-{seq:03d}"
        exists = db.execute(
            select(ArchiveVolume.id).where(ArchiveVolume.project_id == project_id,
                                           ArchiveVolume.volume_no == code)
        ).first()
        if not exists:
            return code
        seq += 1


def list_volumes(db: Session, user: User, project_id: str) -> list[dict]:
    check_project_access(db, user, project_id)
    rows = list(db.execute(
        select(ArchiveVolume).where(ArchiveVolume.project_id == project_id)
        .order_by(ArchiveVolume.volume_no)
    ).scalars().all())
    counts = dict(db.execute(
        select(ArchiveItem.volume_id, func.count(ArchiveItem.id))
        .join(ArchiveVolume, ArchiveVolume.id == ArchiveItem.volume_id)
        .where(ArchiveVolume.project_id == project_id)
        .group_by(ArchiveItem.volume_id)
    ).all())
    return [_volume_out(r, int(counts.get(r.id, 0))) for r in rows]


def get_volume(db: Session, user: User, volume_id: str) -> dict:
    row, _ = _volume(db, user, volume_id)
    items = _items(db, row.id)
    docs = {}
    if items:
        docs = {d.id: d for d in db.execute(
            select(Document).where(Document.id.in_([i.document_id for i in items]))
        ).scalars().all()}
    return {"volume": _volume_out(row, len(items)),
            "items": [_item_out(i, docs) for i in items]}


def create_volume(db: Session, user: User, request: Request, project_id: str,
                  payload) -> dict:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    if payload.category not in VOLUME_CATEGORIES:
        err(422, "INVALID_VOLUME_CATEGORY", "非法的案卷类别")
    volume_no = (payload.volume_no or "").strip() or _next_volume_no(db, project_id)
    exists = db.execute(
        select(ArchiveVolume.id).where(ArchiveVolume.project_id == project_id,
                                       ArchiveVolume.volume_no == volume_no)
    ).first()
    if exists:
        err(409, "ARCHIVE_VOLUME_EXISTS", "案卷号已存在")
    row = ArchiveVolume(project_id=project_id, volume_no=volume_no, title=payload.title,
                        category=payload.category, remark=payload.remark, created_by=user.id)
    db.add(row)
    db.flush()
    record_audit(db, request, "archive.volume.create", "archive_volume", row.id, project_id,
                 {"volume_no": volume_no, "title": payload.title})
    db.commit()
    db.refresh(row)
    return _volume_out(row, 0)


def update_volume(db: Session, user: User, request: Request, volume_id: str, payload) -> dict:
    row, project = _volume(db, user, volume_id, "editor")
    _draft_only(row, project, user)
    if payload.category is not None and payload.category not in VOLUME_CATEGORIES:
        err(422, "INVALID_VOLUME_CATEGORY", "非法的案卷类别")
    for field in ("title", "category", "remark"):
        value = getattr(payload, field)
        if value is not None:
            setattr(row, field, value)
    record_audit(db, request, "archive.volume.update", "archive_volume", row.id, row.project_id,
                 {"title": row.title})
    db.commit()
    db.refresh(row)
    return _volume_out(row, len(_items(db, row.id)))


def delete_volume(db: Session, user: User, request: Request, volume_id: str) -> None:
    row, project = _volume(db, user, volume_id, "editor")
    _draft_only(row, project, user)
    record_audit(db, request, "archive.volume.delete", "archive_volume", row.id, row.project_id,
                 {"volume_no": row.volume_no, "items": len(_items(db, row.id))})
    db.delete(row)
    db.commit()


def list_items(db: Session, user: User, volume_id: str) -> list[dict]:
    row, _ = _volume(db, user, volume_id)
    items = _items(db, row.id)
    docs = {}
    if items:
        docs = {d.id: d for d in db.execute(
            select(Document).where(Document.id.in_([i.document_id for i in items]))
        ).scalars().all()}
    return [_item_out(i, docs) for i in items]


def _check_code_unique(db: Session, project_id: str, archive_code: str,
                       exclude_id: Optional[str] = None) -> None:
    if not archive_code:
        return
    stmt = select(ArchiveItem.id).join(ArchiveVolume, ArchiveVolume.id == ArchiveItem.volume_id).where(
        ArchiveVolume.project_id == project_id, ArchiveItem.archive_code == archive_code)
    if exclude_id:
        stmt = stmt.where(ArchiveItem.id != exclude_id)
    if db.execute(stmt).first():
        err(409, "ARCHIVE_CODE_EXISTS", "档号在本工程内已被使用")


def _catalog_item(db: Session, catalog_item_id: str) -> Optional[ArchiveCatalogItem]:
    """校验目录条目存在；空字符串表示不挂目录，返回 None。"""
    if not catalog_item_id:
        return None
    item = db.get(ArchiveCatalogItem, catalog_item_id)
    if item is None:
        err(404, "CATALOG_ITEM_NOT_FOUND", "归档目录条目不存在")
    return item


def add_item(db: Session, user: User, request: Request, volume_id: str, payload) -> dict:
    row, project = _volume(db, user, volume_id, "editor")
    _draft_only(row, project, user)
    doc = db.get(Document, payload.document_id)
    if not doc or doc.project_id != row.project_id:
        err(404, "DOCUMENT_NOT_FOUND", "资料不存在")
    if doc.status not in ARCHIVABLE_STATUSES:
        err(409, "DOCUMENT_NOT_APPROVED_FOR_ARCHIVE", "资料未通过审核，不能组卷")
    catalog_item = _catalog_item(db, getattr(payload, "catalog_item_id", "") or "")
    archive_code = (payload.archive_code or "").strip()
    _check_code_unique(db, row.project_id, archive_code)
    exists = db.execute(
        select(ArchiveItem.id).where(ArchiveItem.volume_id == row.id,
                                     ArchiveItem.document_id == doc.id,
                                     ArchiveItem.archive_code == archive_code)
    ).first()
    if exists:
        err(409, "ARCHIVE_ITEM_EXISTS", "该资料已在卷内")
    version = db.execute(
        select(DocumentVersion).where(DocumentVersion.document_id == doc.id,
                                      DocumentVersion.version == doc.version)
    ).scalars().first()
    order_no = payload.order_no
    if order_no is None:
        order_no = (db.execute(
            select(func.max(ArchiveItem.order_no)).where(ArchiveItem.volume_id == row.id)
        ).scalar() or 0) + 1
    item = ArchiveItem(
        volume_id=row.id, document_id=doc.id,
        document_version_id=version.id if version else None,
        order_no=order_no, archive_code=archive_code,
        title_snapshot=doc.title, version_snapshot=doc.version, note=payload.note,
        catalog_item_id=catalog_item.id if catalog_item else None,
    )
    db.add(item)
    db.flush()
    record_audit(db, request, "archive.item.create", "archive_item", item.id, row.project_id,
                 {"volume_id": row.id, "document_id": doc.id, "archive_code": archive_code,
                  "version": doc.version})
    db.commit()
    db.refresh(item)
    return _item_out(item, {doc.id: doc})


def update_item(db: Session, user: User, request: Request, item_id: str, payload) -> dict:
    item = db.get(ArchiveItem, item_id)
    if not item:
        err(404, "ARCHIVE_ITEM_NOT_FOUND", "卷内条目不存在")
    row, project = _volume(db, user, item.volume_id, "editor")
    _draft_only(row, project, user)
    if payload.archive_code is not None:
        code = payload.archive_code.strip()
        _check_code_unique(db, row.project_id, code, exclude_id=item.id)
        item.archive_code = code
    if payload.order_no is not None:
        item.order_no = payload.order_no
    if payload.note is not None:
        item.note = payload.note
    if payload.catalog_item_id is not None:
        catalog_item = _catalog_item(db, payload.catalog_item_id)
        item.catalog_item_id = catalog_item.id if catalog_item else None
    record_audit(db, request, "archive.item.update", "archive_item", item.id, row.project_id,
                 {"order_no": item.order_no, "archive_code": item.archive_code})
    db.commit()
    db.refresh(item)
    doc = db.get(Document, item.document_id)
    return _item_out(item, {doc.id: doc} if doc else {})


def remove_item(db: Session, user: User, request: Request, item_id: str) -> None:
    item = db.get(ArchiveItem, item_id)
    if not item:
        err(404, "ARCHIVE_ITEM_NOT_FOUND", "卷内条目不存在")
    row, project = _volume(db, user, item.volume_id, "editor")
    _draft_only(row, project, user)
    record_audit(db, request, "archive.item.delete", "archive_item", item.id, row.project_id,
                 {"volume_id": row.id, "document_id": item.document_id})
    db.delete(item)
    db.commit()


def reorder_items(db: Session, user: User, request: Request, volume_id: str, item_ids: list[str]) -> list[dict]:
    row, project = _volume(db, user, volume_id, "editor")
    _draft_only(row, project, user)
    items = {i.id: i for i in _items(db, row.id)}
    if set(item_ids) != set(items):
        err(400, "INVALID_ITEM_ORDER", "排序列表必须包含卷内全部条目且不重复")
    for index, item_id in enumerate(item_ids, start=1):
        items[item_id].order_no = index
    record_audit(db, request, "archive.volume.reorder", "archive_volume", row.id, row.project_id,
                 {"count": len(item_ids)})
    db.commit()
    return list_items(db, user, volume_id)


def lock_volume(db: Session, user: User, request: Request, volume_id: str) -> dict:
    row, project = _volume(db, user, volume_id, "editor")
    check_project_writable(project, user)
    if row.status == "handed_over":
        err(409, "VOLUME_HANDED_OVER", "案卷已移交")
    items = _items(db, row.id)
    if not items:
        err(422, "EMPTY_VOLUME", "空卷不能锁定")
    docs = {d.id: d for d in db.execute(
        select(Document).where(Document.id.in_([i.document_id for i in items]))
    ).scalars().all()}
    blocked = [i for i in items
               if (docs.get(i.document_id).status if docs.get(i.document_id) else "") not in ARCHIVABLE_STATUSES]
    if blocked:
        err(409, "VOLUME_HAS_UNAPPROVED", f"卷内有 {len(blocked)} 份资料未通过审核",
            details={"document_ids": [i.document_id for i in blocked]})
    row.status = "locked"
    record_audit(db, request, "archive.volume.lock", "archive_volume", row.id, row.project_id,
                 {"items": len(items)})
    db.commit()
    db.refresh(row)
    return _volume_out(row, len(items))


def handover(db: Session, user: User, request: Request, volume_id: str, payload) -> dict:
    row, project = _volume(db, user, volume_id, "editor")
    check_project_writable(project, user)
    if row.status == "handed_over":
        err(409, "VOLUME_HANDED_OVER", "案卷已移交")
    if row.status != "locked":
        err(409, "VOLUME_NOT_LOCKED", "只有已锁定的案卷可以移交")
    row.status = "handed_over"
    row.handover_to = payload.handover_to
    row.handover_at = payload.handover_at or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    row.handover_evidence = payload.handover_evidence or {}
    record_audit(db, request, "archive.volume.handover", "archive_volume", row.id, row.project_id,
                 {"handover_to": row.handover_to, "handover_at": row.handover_at})
    db.commit()
    db.refresh(row)
    return _volume_out(row, len(_items(db, row.id)))


def export_package(db: Session, user: User, request: Request, volume_id: str) -> tuple[bytes, str]:
    row, _ = _volume(db, user, volume_id, "reviewer")
    items = _items(db, row.id)
    if not items:
        err(422, "EMPTY_VOLUME", "空卷不能导出")
    docs = {d.id: d for d in db.execute(
        select(Document).where(Document.id.in_([i.document_id for i in items]))
    ).scalars().all()}
    manifest = {
        "volume": {
            "volume_no": row.volume_no, "title": row.title, "category": row.category,
            "status": row.status, "handover_to": row.handover_to,
            "handover_at": row.handover_at, "project_id": row.project_id,
            "item_count": len(items),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
        "items": [
            {"order_no": i.order_no, "archive_code": i.archive_code, "title": i.title_snapshot,
             "version": i.version_snapshot, "document_id": i.document_id,
             "document_version_id": i.document_version_id,
             "document_status": docs.get(i.document_id).status if docs.get(i.document_id) else ""}
            for i in items
        ],
    }
    csv_buffer = io.StringIO()
    writer = csv.writer(csv_buffer)
    writer.writerow(["序号", "档号", "资料名称", "版本", "资料状态", "备注"])
    for i in items:
        doc = docs.get(i.document_id)
        writer.writerow([i.order_no, i.archive_code, i.title_snapshot, i.version_snapshot,
                         doc.status if doc else "", i.note])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr("volume-index.csv", "\ufeff" + csv_buffer.getvalue())
    record_audit(db, request, "archive.volume.export", "archive_volume", row.id, row.project_id,
                 {"items": len(items)})
    db.commit()
    filename = f"{row.volume_no}-{row.title}.zip".replace("/", "_")
    return buffer.getvalue(), filename


def summary(db: Session, user: User, project_id: str) -> dict:
    check_project_access(db, user, project_id)
    volumes = list(db.execute(
        select(ArchiveVolume).where(ArchiveVolume.project_id == project_id)
    ).scalars().all())
    by_status: dict[str, int] = {}
    for row in volumes:
        by_status[row.status] = by_status.get(row.status, 0) + 1
    total_items = db.execute(
        select(func.count(ArchiveItem.id)).join(ArchiveVolume, ArchiveVolume.id == ArchiveItem.volume_id)
        .where(ArchiveVolume.project_id == project_id)
    ).scalar() or 0
    return {"volumes": len(volumes), "items": int(total_items), "by_status": by_status}


def coverage(db: Session, user: User, project_id: str, catalog_code: str,
             catalog_version: str) -> dict:
    """按归档目录统计本项目还缺哪些应归档资料。

    只统计目录中 `archive_state == "archive"`（● 归档保存）的条目：
    标 `○` 的是过程保存，本来就不要求进馆，计进缺项只会制造假警报。
    """
    check_project_access(db, user, project_id)
    catalog_rows = list(db.execute(
        select(ArchiveCatalogItem).where(
            ArchiveCatalogItem.catalog_code == catalog_code,
            ArchiveCatalogItem.catalog_version == catalog_version,
            ArchiveCatalogItem.archive_state == "archive",
        ).order_by(ArchiveCatalogItem.item_no)
    ).scalars().all())

    linked = db.execute(
        select(ArchiveItem.catalog_item_id, ArchiveItem.volume_id, ArchiveItem.archive_code)
        .join(ArchiveVolume, ArchiveVolume.id == ArchiveItem.volume_id)
        .where(ArchiveVolume.project_id == project_id,
               ArchiveItem.catalog_item_id.isnot(None))
    ).all()
    by_catalog: dict[str, dict] = {}
    for catalog_item_id, volume_id, archive_code in linked:
        by_catalog.setdefault(catalog_item_id, {"volume_id": volume_id,
                                                "archive_code": archive_code})

    items = []
    missing = 0
    for row in catalog_rows:
        hit = by_catalog.get(row.id)
        if hit is None:
            missing += 1
        items.append({
            "catalog_item_id": row.id,
            "item_no": row.item_no,
            "category_code": row.category_code,
            "name": row.name,
            "volume_id": hit["volume_id"] if hit else None,
            "archive_code": hit["archive_code"] if hit else None,
        })
    return {
        "catalog_code": catalog_code,
        "catalog_version": catalog_version,
        "total": len(catalog_rows),
        "covered": len(catalog_rows) - missing,
        "missing": missing,
        "items": items,
    }
