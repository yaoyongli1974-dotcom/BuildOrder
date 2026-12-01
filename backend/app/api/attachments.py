from pathlib import Path

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import err
from app.models.attachment import Attachment
from app.schemas.attachment import AttachmentOut
from app.schemas.common import MessageOut
from app.services.permission import get_document_access, check_project_writable
from app.services.storage import storage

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
    rel, checksum = storage.save(content, file.filename or "attachment", f"attachments/{doc.project_id[:8]}")
    att = Attachment(
        project_id=doc.project_id, document_id=doc.id,
        original_name=Path(file.filename or "attachment").name,
        stored_name=Path(rel).name, relative_path=rel,
        content_type=ALLOWED[suffix], size=len(content), checksum=checksum,
        uploaded_by=user.id,
    )
    db.add(att)
    record_audit(db, request, "attachment.upload", "attachment", att.id, doc.project_id,
                 {"filename": att.original_name, "size": att.size})
    db.commit()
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
    path = storage.path_for(att.relative_path)
    return FileResponse(path, filename=att.original_name, media_type=att.content_type)


@router.delete("/attachments/{attachment_id}", response_model=MessageOut, summary="删除附件（审计）")
def delete_attachment(attachment_id: str, request: Request, db: Session = Depends(get_db),
                      user=Depends(get_current_user)):
    att = db.get(Attachment, attachment_id)
    if not att:
        err(404, "ATTACHMENT_NOT_FOUND", "附件不存在")
    from app.services.permission import check_project_access
    check_project_access(db, user, att.project_id, "editor")
    record_audit(db, request, "attachment.delete", "attachment", att.id, att.project_id,
                 {"filename": att.original_name})
    storage.delete(att.relative_path)
    db.delete(att)
    db.commit()
    return MessageOut(message="附件已删除")
