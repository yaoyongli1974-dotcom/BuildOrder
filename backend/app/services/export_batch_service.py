"""批量导出：后台任务、ZIP 打包、逐文件完整性与 SHA-256 校验清单。"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.database import SessionLocal
from app.core.errors import err
from app.models.document import Document, DocumentData
from app.models.export import ExportJob
from app.models.product import ExportBatch
from app.models.project import Project
from app.models.template import TemplateVersion
from app.services import export_service
from app.services.permission import check_project_access, check_project_permission
from app.services.storage import storage
from app.services.tenant_guard import guard_job

MAX_BATCH_EXPORT = 500


def _safe_name(text: str, fallback: str = "资料") -> str:
    cleaned = re.sub(r'[\\\\/:*?"<>|\r\n\t]+', "_", (text or "").strip())
    cleaned = cleaned.strip(". ")[:80]
    return cleaned or fallback


def create_batch(db: Session, user, project_id: str, payload, request=None) -> tuple[ExportBatch, bool]:
    # "export" 是能力名而不是角色名；此前误用 check_project_access 会让
    # 非 system_admin 的成员一律因 ROLE_RANK 查不到而 403。
    check_project_permission(db, user, project_id, "export")
    query = select(Document).where(Document.project_id == project_id)
    if payload.document_ids:
        query = query.where(Document.id.in_(payload.document_ids[:MAX_BATCH_EXPORT]))
    if payload.category_id:
        query = query.where(Document.category_id == payload.category_id)
    if payload.status:
        query = query.where(Document.status == payload.status)
    docs = db.execute(query.order_by(Document.title)).scalars().all()
    if not docs:
        err(422, "NOTHING_TO_EXPORT", "当前范围没有可导出的资料")
    if len(docs) > MAX_BATCH_EXPORT:
        err(422, "BATCH_TOO_LARGE", f"单次最多导出 {MAX_BATCH_EXPORT} 份资料")
    if payload.document_ids and len(docs) != len(set(payload.document_ids)):
        err(404, "DOCUMENT_NOT_FOUND", "部分资料不存在或不属于当前工程")
    scope = {"document_ids": [d.id for d in docs], "category_id": payload.category_id,
             "status": payload.status, "count": len(docs)}
    batch = ExportBatch(
        project_id=project_id, export_format=payload.export_format, scope=scope,
        status="queued", total_count=len(docs), created_by=user.id,
        file_name="",
    )
    db.add(batch)
    db.flush()
    record_audit(db, request, "export.batch_create", "export_batch", batch.id, project_id,
                 {"format": payload.export_format, "count": len(docs)})
    db.commit()
    db.refresh(batch)
    return batch, True


def _all_documents(db: Session, project_id: str, ids: list[str]) -> list[Document]:
    return list(db.execute(select(Document).where(
        Document.project_id == project_id, Document.id.in_(ids))).scalars().all())


def run_batch(batch_id: str) -> None:
    db = SessionLocal()
    try:
        claimed = db.execute(update(ExportBatch).where(
            ExportBatch.id == batch_id, ExportBatch.status == "queued").values(
            status="running", started_at=utcnow())).rowcount
        db.commit()
        if not claimed:
            return
        batch = db.get(ExportBatch, batch_id)
        # 入队后权限可能已撤销：真正导出前按当前数据库状态复核租户上下文。
        if not guard_job(db, batch, capability="export"):
            return
        project = db.get(Project, batch.project_id)
        scope = batch.scope or {}
        doc_ids = scope.get("document_ids") or []
        fmt = batch.export_format
        created_by = batch.created_by
        project_id = batch.project_id
        code = project.code if project else project_id[:8]
    finally:
        db.close()

    from app.models.user import User
    db = SessionLocal()
    try:
        user = db.get(User, created_by)
    finally:
        db.close()

    manifest: list[dict] = []
    files: list[tuple[str, bytes]] = []
    for idx, doc_id in enumerate(doc_ids, start=1):
        db = SessionLocal()
        try:
            current_batch = db.get(ExportBatch, batch_id)
            if not current_batch or not guard_job(db, current_batch, capability="export"):
                return
            doc = db.get(Document, doc_id)
            if not doc or doc.project_id != project_id:
                manifest.append({"document_id": doc_id, "title": "", "error": "资料不存在",
                                 "status": "failed"})
                continue
            dd = db.execute(select(DocumentData).where(
                DocumentData.document_id == doc.id)).scalar_one_or_none()
            ver = db.get(TemplateVersion, doc.template_version_id)
            project = db.get(Project, project_id)
            if dd is None or ver is None or project is None:
                manifest.append({"document_id": doc.id, "title": doc.title,
                                 "error": "资料数据或模板缺失", "status": "failed"})
                continue
            job = (export_service.export_xlsx(db, user, doc, dd, ver)
                   if fmt == "xlsx" else export_service.export_pdf(db, user, doc, dd, ver, project))
            path = storage.path_for(job.file_path)
            if not path.exists() or path.stat().st_size <= 0:
                manifest.append({"document_id": doc.id, "title": doc.title,
                                 "error": "导出文件不存在或为空", "status": "failed",
                                 "export_job_id": job.id})
                continue
            content = path.read_bytes()
            header_ok = (content[:4] == b"PK\x03\x04") if fmt == "xlsx" else content[:5] == b"%PDF-"
            if not header_ok:
                manifest.append({"document_id": doc.id, "title": doc.title,
                                 "error": "导出文件头校验失败", "status": "failed",
                                 "export_job_id": job.id})
                continue
            job.batch_id = batch_id
            db.add(job)
            db.commit()
            entry = f"{idx:03d}_{_safe_name(doc.title)}.{fmt}"
            files.append((entry, content))
            manifest.append({
                "document_id": doc.id, "title": doc.title, "status": "done",
                "export_job_id": job.id, "entry": entry, "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(), "version": doc.version,
            })
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            manifest.append({"document_id": doc_id,
                             "error": str(getattr(exc, "message", str(exc)))[:500],
                             "status": "failed"})
        finally:
            db.close()

    succeeded = len([m for m in manifest if m.get("status") == "done"])
    failed = len(manifest) - succeeded
    db = SessionLocal()
    try:
        batch = db.get(ExportBatch, batch_id)
        if not batch:
            return
        batch.manifest = {"entries": manifest, "generated_at": str(utcnow()),
                          "format": fmt, "project_code": code}
        batch.succeeded_count = succeeded
        batch.failed_count = failed
        batch.finished_at = utcnow()
        if not files:
            batch.status = "failed"
            batch.error = "没有成功导出的资料"
            db.add(batch)
            db.commit()
            return
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for entry, content in files:
                zf.writestr(entry, content)
            zf.writestr("manifest.json", __import__("json").dumps(
                batch.manifest, ensure_ascii=False, indent=2))
        data = buffer.getvalue()
        with zipfile.ZipFile(io.BytesIO(data)) as check:
            bad = check.testzip()
            if bad:
                batch.status = "failed"
                batch.error = f"ZIP 校验失败: {bad}"
                db.add(batch)
                db.commit()
                return
        filename = f"{_safe_name(code)}_资料导出_{batch.id[:8]}.zip"
        rel, digest = storage.save(data, filename, f"export_batches/{batch.project_id[:8]}")
        batch.file_path = rel
        batch.file_name = filename
        batch.file_size = len(data)
        if digest != hashlib.sha256(data).hexdigest():
            raise RuntimeError("storage digest mismatch")
        batch.manifest = {**batch.manifest, "zip_sha256": hashlib.sha256(data).hexdigest()}
        batch.status = "completed" if failed == 0 else "partial_failed"
        if failed:
            batch.error = f"{failed} 份资料导出失败"
        db.add(batch)
        db.commit()
    finally:
        db.close()


def list_batches(db: Session, user, project_id: str, limit: int = 50) -> list[ExportBatch]:
    check_project_access(db, user, project_id, "viewer")
    return list(db.execute(select(ExportBatch).where(
        ExportBatch.project_id == project_id).order_by(
        ExportBatch.created_at.desc()).limit(min(limit, 100))).scalars().all())


def get_batch(db: Session, user, project_id: str, batch_id: str,
              capability: str | None = None) -> ExportBatch:
    if capability:
        check_project_permission(db, user, project_id, capability)
    else:
        check_project_access(db, user, project_id, "viewer")
    batch = db.get(ExportBatch, batch_id)
    if not batch or batch.project_id != project_id:
        err(404, "EXPORT_BATCH_NOT_FOUND", "批量导出任务不存在")
    return batch
