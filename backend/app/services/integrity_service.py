"""文件完整性巡检、孤儿检测与安全修复。"""
from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.attachment import Attachment
from app.models.migration_job import StorageIntegrityReport
from app.models.project import Project, ProjectMember
from app.services.permission import check_project_access
from app.services.storage import storage


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_check(db: Session, user, project_id: str | None = None,
              request=None) -> StorageIntegrityReport:
    if project_id:
        check_project_access(db, user, project_id, "editor")
        q = select(Attachment).where(Attachment.project_id == project_id)
        scope = "project"
    else:
        if user.role != "system_admin":
            err(403, "ADMIN_REQUIRED", "仅系统管理员可执行全局存储巡检")
        q = select(Attachment)
        scope = "global"
    attachments = list(db.execute(q).scalars())
    # 孤儿判定必须对照全库引用；工程级只扫描该工程附件目录，避免误报其他工程文件。
    all_refs = set(db.execute(select(Attachment.relative_path)).scalars())
    prefix = f"attachments/{project_id[:8]}/" if project_id else None
    missing, size_mismatch, hash_mismatch, ok = [], [], [], 0
    for att in attachments:
        try:
            exists = storage.exists(att.relative_path)
        except Exception:
            exists = False
        if not exists:
            missing.append({"attachment_id": att.id, "path": att.relative_path,
                            "project_id": att.project_id})
            att.storage_status = "missing"
            att.verified_at = utcnow()
            db.add(att)
            continue
        size = storage.size(att.relative_path)
        if att.size and size != att.size:
            size_mismatch.append({"attachment_id": att.id, "expected": att.size,
                                  "actual": size})
        try:
            digest = _sha256(storage.read(att.relative_path))
        except Exception:
            digest = ""
        if att.checksum and digest and digest != att.checksum:
            hash_mismatch.append({"attachment_id": att.id, "expected": att.checksum,
                                  "actual": digest})
        att.verified_at = utcnow()
        att.verified_size = size
        if not att.storage_status == "missing":
            att.storage_status = "active"
        db.add(att)
        if (not att.size or size == att.size) and (not att.checksum or digest == att.checksum):
            ok += 1
    orphans = []
    try:
        for relative in storage.iter_files():
            if prefix and not relative.startswith(prefix):
                continue
            if relative not in all_refs:
                orphans.append(relative)
            if len(orphans) >= 2000:
                break
    except Exception:
        orphans = []
    report = StorageIntegrityReport(
        project_id=project_id, scope=scope, status="completed",
        checked_count=len(attachments), missing_count=len(missing),
        orphan_count=len(orphans), size_mismatch_count=len(size_mismatch),
        hash_mismatch_count=len(hash_mismatch),
        details={
            "ok_count": ok, "missing": missing[:500], "orphans": orphans[:500],
            "size_mismatch": size_mismatch[:500], "hash_mismatch": hash_mismatch[:500],
            "backend": storage.name,
        },
        created_by=user.id,
    )
    db.add(report)
    record_audit(db, request, "storage.integrity_check", "storage_report", report.id,
                 project_id, summary={"checked": len(attachments), "missing": len(missing),
                                      "orphans": len(orphans),
                                      "hash_mismatch": len(hash_mismatch)})
    db.commit()
    db.refresh(report)
    return report


def report_detail(report: StorageIntegrityReport) -> dict:
    return {
        "id": report.id, "project_id": report.project_id, "scope": report.scope,
        "status": report.status, "checked_count": report.checked_count,
        "missing_count": report.missing_count, "orphan_count": report.orphan_count,
        "size_mismatch_count": report.size_mismatch_count,
        "hash_mismatch_count": report.hash_mismatch_count,
        "details": report.details, "created_by": report.created_by,
        "created_at": report.created_at,
    }


def list_reports(db: Session, user, project_id: str | None = None,
                 limit: int = 20) -> list[dict]:
    q = select(StorageIntegrityReport)
    if project_id:
        check_project_access(db, user, project_id)
        q = q.where(StorageIntegrityReport.project_id == project_id)
    elif user.role != "system_admin":
        ids = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
        q = q.where(StorageIntegrityReport.project_id.in_(ids))
    rows = db.execute(q.order_by(StorageIntegrityReport.created_at.desc())
                      .limit(max(1, min(limit, 100)))).scalars().all()
    return [report_detail(r) for r in rows]


def delete_orphans(db: Session, user, report_id: str, paths: list[str],
                   request=None) -> dict:
    report = db.get(StorageIntegrityReport, report_id)
    if not report:
        err(404, "STORAGE_REPORT_NOT_FOUND", "完整性报告不存在")
    if report.project_id:
        check_project_access(db, user, report.project_id, "editor")
    elif user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可清理全局孤儿文件")
    allowed = set((report.details or {}).get("orphans") or [])
    deleted, skipped = [], []
    for path in paths or []:
        if path not in allowed:
            skipped.append({"path": path, "reason": "不在该报告记录的孤儿列表中"})
            continue
        try:
            storage.delete(path)
            deleted.append(path)
        except Exception:
            skipped.append({"path": path, "reason": "删除失败"})
    record_audit(db, request, "storage.orphan_delete", "storage_report", report.id,
                 report.project_id, summary={"deleted": deleted, "skipped": skipped})
    db.commit()
    return {"deleted": deleted, "skipped": skipped}


def repair_missing(db: Session, user, report_id: str, request=None) -> dict:
    report = db.get(StorageIntegrityReport, report_id)
    if not report:
        err(404, "STORAGE_REPORT_NOT_FOUND", "完整性报告不存在")
    if report.project_id:
        check_project_access(db, user, report.project_id, "editor")
    elif user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可修复全局报告")
    missing = (report.details or {}).get("missing") or []
    updated = 0
    for item in missing:
        att = db.get(Attachment, item.get("attachment_id"))
        if att:
            att.storage_status = "missing"
            db.add(att)
            updated += 1
    record_audit(db, request, "storage.repair_missing", "storage_report", report.id,
                 report.project_id, summary={"marked_missing": updated})
    db.commit()
    return {"marked_missing": updated,
            "note": "缺失文件不会被伪造或自动删除数据库记录，请从备份恢复或重新上传"}
