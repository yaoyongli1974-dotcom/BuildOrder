"""文件完整性巡检、孤儿检测与安全修复。"""
from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.attachment import Attachment
from app.models.migration_job import StorageIntegrityReport
from app.models.organization import OrganizationMember
from app.models.project import Project, ProjectMember
from app.models.user import Organization
from app.services.permission import check_project_access, check_project_writable
from app.services.storage import (
    StorageNotFound, StorageUnavailable, storage,
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_check(db: Session, user, project_id: str | None = None,
              request=None) -> StorageIntegrityReport:
    if project_id:
        project = check_project_access(db, user, project_id, "editor")
        check_project_writable(project, user)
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
    storage_errors: list[dict] = []
    for att in attachments:
        try:
            exists = storage.exists(att.relative_path)
        except StorageUnavailable as exc:
            # 存储后端不可用时绝不能把附件标记为 missing，否则会把一次 S3 抖动
            # 变成大规模“数据丢失”。保留原状态并让报告标记 failed。
            storage_errors.append({"attachment_id": att.id, "path": att.relative_path,
                                   "error": str(exc)[:200]})
            continue
        if not exists:
            missing.append({"attachment_id": att.id, "path": att.relative_path,
                            "project_id": att.project_id})
            att.storage_status = "missing"
            att.verified_at = utcnow()
            db.add(att)
            continue
        try:
            size = storage.size(att.relative_path)
            digest = _sha256(storage.read(att.relative_path))
        except StorageUnavailable as exc:
            storage_errors.append({"attachment_id": att.id, "path": att.relative_path,
                                   "error": str(exc)[:200]})
            continue
        except StorageNotFound:
            missing.append({"attachment_id": att.id, "path": att.relative_path,
                            "project_id": att.project_id})
            att.storage_status = "missing"
            att.verified_at = utcnow()
            db.add(att)
            continue
        size_bad = bool(att.size and size != att.size)
        hash_bad = bool(att.checksum and digest and digest != att.checksum)
        if size_bad:
            size_mismatch.append({"attachment_id": att.id, "expected": att.size,
                                  "actual": size})
        if hash_bad:
            hash_mismatch.append({"attachment_id": att.id, "expected": att.checksum,
                                  "actual": digest})
        att.verified_at = utcnow()
        att.verified_size = size
        # 文件已存在即回正；大小或哈希不符则标记损坏并拒绝下载。
        att.storage_status = "corrupt" if hash_bad else ("mismatch" if size_bad else "active")
        db.add(att)
        if not size_bad and not hash_bad:
            ok += 1
    orphans = []
    orphan_scan_failed = False
    try:
        for relative in storage.iter_files():
            if prefix and not relative.startswith(prefix):
                continue
            if relative not in all_refs:
                orphans.append(relative)
            if len(orphans) >= 2000:
                break
    except StorageUnavailable:
        orphan_scan_failed = True
    report = StorageIntegrityReport(
        project_id=project_id, scope=scope,
        status="failed" if (storage_errors or orphan_scan_failed) else "completed",
        checked_count=len(attachments), missing_count=len(missing),
        orphan_count=len(orphans), size_mismatch_count=len(size_mismatch),
        hash_mismatch_count=len(hash_mismatch),
        details={
            "ok_count": ok, "missing": missing[:500], "orphans": orphans[:500],
            "size_mismatch": size_mismatch[:500], "hash_mismatch": hash_mismatch[:500],
            "storage_errors": storage_errors[:200],
            "orphan_scan_failed": orphan_scan_failed,
            "backend": storage.name,
        },
        created_by=user.id,
    )
    db.add(report)
    record_audit(db, request, "storage.integrity_check", "storage_report", report.id,
                 project_id, summary={"checked": len(attachments), "missing": len(missing),
                                      "orphans": len(orphans),
                                      "hash_mismatch": len(hash_mismatch),
                                      "storage_errors": len(storage_errors),
                                      "status": report.status})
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
        # 与项目详情一致的租户隔离：仅活跃组织成员可查看其组织工程报告。
        org_ids = select(OrganizationMember.organization_id).join(
            Organization, Organization.id == OrganizationMember.organization_id,
        ).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.status == "active",
            Organization.status == "active",
        )
        allowed = select(Project.id).where(
            Project.id.in_(select(ProjectMember.project_id).where(
                ProjectMember.user_id == user.id)),
            or_(Project.organization_id.is_(None),
                Project.organization_id.in_(org_ids)),
        )
        q = q.where(StorageIntegrityReport.project_id.in_(allowed))
    rows = db.execute(q.order_by(StorageIntegrityReport.created_at.desc())
                      .limit(max(1, min(limit, 100)))).scalars().all()
    return [report_detail(r) for r in rows]


def delete_orphans(db: Session, user, report_id: str, paths: list[str],
                   request=None) -> dict:
    report = db.get(StorageIntegrityReport, report_id)
    if not report:
        err(404, "STORAGE_REPORT_NOT_FOUND", "完整性报告不存在")
    if report.project_id:
        project = check_project_access(db, user, report.project_id, "editor")
        check_project_writable(project, user)
    elif user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可清理全局孤儿文件")
    allowed = set((report.details or {}).get("orphans") or [])
    backend = (report.details or {}).get("backend")
    prefix = f"attachments/{report.project_id[:8]}/" if report.project_id else "attachments/"
    deleted, skipped = [], []
    for path in paths or []:
        if path not in allowed:
            skipped.append({"path": path, "reason": "不在该报告记录的孤儿列表中"})
            continue
        if backend and backend != storage.name:
            skipped.append({"path": path, "reason": "存储后端已变更，拒绝删除"})
            continue
        if not str(path).startswith(prefix) or ".." in Path(path).parts:
            skipped.append({"path": path, "reason": "路径不在受控附件前缀内"})
            continue
        # 删除前重新核对数据库引用，防止报告过期后误删仍被引用的有效对象。
        referenced = db.execute(select(Attachment.id).where(
            Attachment.relative_path == path)).first()
        if referenced:
            skipped.append({"path": path, "reason": "对象已被数据库重新引用"})
            continue
        try:
            if not storage.exists(path):
                skipped.append({"path": path, "reason": "对象已不存在"})
                continue
            storage.delete(path)
            deleted.append(path)
        except StorageUnavailable as exc:
            skipped.append({"path": path, "reason": f"存储不可用: {str(exc)[:120]}"})
        except StorageNotFound:
            skipped.append({"path": path, "reason": "对象已不存在"})
    record_audit(db, request, "storage.orphan_delete", "storage_report", report.id,
                 report.project_id, summary={"deleted": deleted, "skipped": skipped})
    db.commit()
    return {"deleted": deleted, "skipped": skipped}


def repair_missing(db: Session, user, report_id: str, request=None) -> dict:
    report = db.get(StorageIntegrityReport, report_id)
    if not report:
        err(404, "STORAGE_REPORT_NOT_FOUND", "完整性报告不存在")
    if report.project_id:
        project = check_project_access(db, user, report.project_id, "editor")
        check_project_writable(project, user)
    elif user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可修复全局报告")
    missing = (report.details or {}).get("missing") or []
    updated, recovered, still_missing = 0, 0, 0
    for item in missing:
        att = db.get(Attachment, item.get("attachment_id"))
        if not att:
            continue
        if report.project_id and att.project_id != report.project_id:
            continue
        try:
            if not storage.exists(att.relative_path):
                att.storage_status = "missing"
                db.add(att)
                updated += 1
                still_missing += 1
                continue
            size = storage.size(att.relative_path)
            digest = _sha256(storage.read(att.relative_path))
        except (StorageNotFound, StorageUnavailable):
            # 存储故障不能当作“已修复”，保留原状态等待下一次巡检。
            continue
        size_bad = bool(att.size and size != att.size)
        hash_bad = bool(att.checksum and digest and digest != att.checksum)
        att.verified_at = utcnow()
        att.verified_size = size
        att.storage_status = "corrupt" if hash_bad else ("mismatch" if size_bad else "active")
        db.add(att)
        updated += 1
        if att.storage_status == "active":
            recovered += 1
    record_audit(db, request, "storage.repair_missing", "storage_report", report.id,
                 report.project_id, summary={"updated": updated, "recovered": recovered,
                                             "still_missing": still_missing})
    db.commit()
    return {"updated": updated, "recovered": recovered, "still_missing": still_missing,
            # 兼容 v1.3 既有接口字段：本次仍缺失并已标记的数量。
            "marked_missing": still_missing,
            "note": "缺失文件不会被伪造；对象恢复后巡检会自动回正，损坏对象标记为 corrupt"}
