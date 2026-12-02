from pathlib import Path

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import err
from app.models.attachment import Attachment
from app.schemas.attachment import AttachmentOut
from app.schemas.common import MessageOut
from app.services.permission import get_document_access, check_project_writable
from app.services.storage import (
    StorageNotFound, StorageUnavailable, storage,
)
from app.services import organization_service

router = APIRouter(tags=["附件"])

ALLOWED = {
    ".pdf": "application/pdf",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_MAGIC = b"PK\x03\x04"


def _content_matches_suffix(content: bytes, suffix: str) -> bool:
    """按文件魔数校验真实内容，拒绝仅伪造扩展名的上传。"""
    if suffix == ".pdf":
        return content.startswith(b"%PDF-")
    if suffix == ".png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix in {".jpg", ".jpeg"}:
        return content.startswith(b"\xff\xd8\xff")
    if suffix == ".gif":
        return content.startswith((b"GIF87a", b"GIF89a"))
    if suffix == ".webp":
        return content.startswith(b"RIFF") and content[8:12] == b"WEBP"
    if suffix in {".xlsx", ".docx"}:
        return content.startswith(ZIP_MAGIC)
    if suffix in {".xls", ".doc"}:
        return content.startswith(OLE_MAGIC)
    return False


@router.post("/documents/{document_id}/attachments", response_model=AttachmentOut, status_code=201, summary="上传附件")
async def upload_attachment(document_id: str, file: UploadFile = File(...), request: Request = None,
                            db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, project = get_document_access(db, user, document_id, "editor")
    check_project_writable(project, user)
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED:
        err(400, "UNSUPPORTED_FILE_TYPE", "不支持的文件类型，允许 PDF/图片/Excel/Word")
    # 分块读取并限制大小，避免先整体载入内存造成资源耗尽
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > settings.MAX_UPLOAD_SIZE:
            err(413, "FILE_TOO_LARGE", "文件大小超过限制")
        chunks.append(chunk)
    content = b"".join(chunks)
    if not content:
        err(400, "EMPTY_FILE", "文件为空")
    if not _content_matches_suffix(content, suffix):
        err(400, "FILE_CONTENT_MISMATCH", "文件内容与扩展名不一致，已拒绝上传")
    from app.services.billing_service import check_feature
    # 套餐校验可能提交默认套餐，必须在配额临界区之外完成。
    check_feature(db, user, "max_storage_bytes", amount=len(content), project_id=project.id)
    # 结束只读快照（SQLite 需在写锁前无快照），配额锁持有到附件 INSERT 提交。
    db.rollback()
    organization_service.check_quota(db, project.organization_id, "storage_bytes", len(content))
    try:
        rel, checksum = storage.save(content, file.filename or "attachment",
                                     f"attachments/{doc.project_id[:8]}")
    except StorageUnavailable as exc:
        err(503, "STORAGE_UNAVAILABLE", f"存储后端不可用: {str(exc)[:120]}")
    att = Attachment(
        project_id=doc.project_id, document_id=doc.id,
        original_name=Path(file.filename or "attachment").name,
        stored_name=Path(rel).name, relative_path=rel,
        content_type=ALLOWED[suffix], size=len(content), checksum=checksum,
        uploaded_by=user.id, storage_backend=storage.name, storage_status="active",
        verified_at=utcnow(), verified_size=len(content),
    )
    db.add(att)
    organization_service.record_usage(
        db, "storage.upload", len(content), project.organization_id, doc.project_id,
        {"attachment_id": att.id})
    record_audit(db, request, "attachment.upload", "attachment", att.id, doc.project_id,
                 {"filename": att.original_name, "size": att.size})
    try:
        db.commit()
    except Exception:
        # 数据库事务失败必须补偿已写入的对象，避免产生无归属的孤儿文件。
        db.rollback()
        try:
            storage.delete(rel)
        except Exception:
            pass
        raise
    db.refresh(att)
    return AttachmentOut.model_validate(att)


@router.get("/documents/{document_id}/attachments", response_model=list[AttachmentOut], summary="附件列表")
def list_attachments(document_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    doc, _ = get_document_access(db, user, document_id)
    rows = db.execute(select(Attachment).where(Attachment.document_id == doc.id)
                      .order_by(Attachment.created_at.desc())).scalars().all()
    return [AttachmentOut.model_validate(a) for a in rows]


@router.get("/attachments/{attachment_id}/download", summary="下载附件")
def download_attachment(attachment_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    att = db.get(Attachment, attachment_id)
    if not att:
        err(404, "ATTACHMENT_NOT_FOUND", "附件不存在")
    from app.services.permission import check_project_access
    check_project_access(db, user, att.project_id)
    if att.storage_status in {"missing", "corrupt", "mismatch"}:
        err(404, "ATTACHMENT_FILE_MISSING", "附件文件缺失或损坏，请从备份恢复或重新上传")
    try:
        if not storage.exists(att.relative_path):
            err(404, "ATTACHMENT_FILE_MISSING", "附件文件缺失，请从备份恢复或重新上传")
        path = storage.path_for(att.relative_path)
    except StorageUnavailable as exc:
        err(503, "STORAGE_UNAVAILABLE", f"存储后端不可用: {str(exc)[:120]}")
    except StorageNotFound:
        err(404, "ATTACHMENT_FILE_MISSING", "附件文件缺失，请从备份恢复或重新上传")
    from starlette.background import BackgroundTask
    return FileResponse(path, filename=att.original_name, media_type=att.content_type,
                        background=BackgroundTask(storage.discard_materialized, path))


@router.delete("/attachments/{attachment_id}", response_model=MessageOut, summary="删除附件（审计）")
def delete_attachment(attachment_id: str, request: Request, db: Session = Depends(get_db),
                      user=Depends(get_current_user)):
    import logging
    att = db.execute(select(Attachment).where(
        Attachment.id == attachment_id).with_for_update()).scalar_one_or_none()
    if not att:
        err(404, "ATTACHMENT_NOT_FOUND", "附件不存在")
    from app.services.permission import check_project_access
    project = check_project_access(db, user, att.project_id, "editor")
    check_project_writable(project, user)
    record_audit(db, request, "attachment.delete", "attachment", att.id, att.project_id,
                 {"filename": att.original_name})
    rel = att.relative_path
    # 先提交数据库删除，再删除对象：DB 失败时对象仍可重试清理；
    # 对象删除失败只留下可被巡检识别的孤儿，不会出现“记录在、文件已删”的坏读。
    db.delete(att)
    db.commit()
    try:
        storage.delete(rel)
    except (StorageNotFound, StorageUnavailable) as exc:
        logging.getLogger("zhuxu").warning(
            "attachment.delete storage cleanup deferred attachment=%s error=%s",
            attachment_id, type(exc).__name__)
    return MessageOut(message="附件已删除")
