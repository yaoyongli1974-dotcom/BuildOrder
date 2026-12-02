"""跨模板批量迁移：只读评估 + 持久化异步任务（幂等、恢复、取消、重试）。"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.database import SessionLocal
from app.core.errors import ApiError, err
from app.models.document import Document, DocumentData
from app.models.migration_job import ITEM_STATES, JOB_STATES, MigrationJob, MigrationJobItem
from app.models.project import Project
from app.models.template import Template, TemplateVersion
from app.models.user import User
from app.services import migration_service
from app.services.permission import check_project_access, check_project_writable
from app.services.tenant_guard import guard_job

MAX_JOB_DOCUMENTS = 500
MAX_ITEM_ATTEMPTS = 3


def _now() -> datetime:
    return utcnow()


def _load_documents(db: Session, project_id: str, document_ids: list[str] | None) -> list[Document]:
    q = select(Document).where(Document.project_id == project_id)
    if document_ids:
        q = q.where(Document.id.in_(document_ids))
    return list(db.execute(q.order_by(Document.created_at)).scalars())


def assess_batch(db: Session, user, project_id: str, target_version_id: str,
                 document_ids: list[str] | None = None, mapping: dict | None = None) -> dict:
    """只读评估：不写迁移记录、不修改资料、不改变模板绑定。"""
    project = check_project_access(db, user, project_id, "editor")
    docs = _load_documents(db, project_id, document_ids)
    if document_ids and len(docs) != len(set(document_ids)):
        err(404, "DOCUMENT_NOT_FOUND", "部分资料不存在或不属于该项目")
    if len(docs) > MAX_JOB_DOCUMENTS:
        err(422, "BATCH_TOO_LARGE", f"单次评估最多 {MAX_JOB_DOCUMENTS} 份资料")
    target = db.get(TemplateVersion, target_version_id)
    if not target or target.status not in {"published", "active"}:
        err(404, "TARGET_VERSION_UNAVAILABLE", "目标模板版本不存在或未发布")
    from app.services.template_service import can_view_template
    target_tpl = db.get(Template, target.template_id)
    if not target_tpl or not can_view_template(target_tpl, user, db):
        err(404, "TARGET_VERSION_UNAVAILABLE", "目标模板版本不存在或未发布")

    items: list[dict] = []
    summary = {
        "total": len(docs), "migratable": 0, "needs_manual": 0, "blocked": 0,
        "already_current": 0, "field_mappings": 0, "type_conversions": 0,
        "dropped_fields": 0, "formula_resets": 0,
        "conflicts": 0, "validation_errors": 0, "lost_cells": 0,
    }
    estimated_cells = 0
    for doc in docs:
        if doc.template_version_id == target.id:
            summary["already_current"] += 1
            items.append({"document_id": doc.id, "title": doc.title,
                          "status": "already_current", "can_migrate": False,
                          "reason": "资料已绑定目标模板版本"})
            continue
        try:
            analysis = migration_service.preview(
                db, user, doc, target_version_id, mapping)
        except ApiError as exc:
            summary["blocked"] += 1
            items.append({
                "document_id": doc.id, "title": doc.title,
                "version": doc.version, "status": "blocked",
                "can_migrate": False, "error_code": exc.code,
                "error": exc.message,
            })
            continue
        conflicts = analysis.get("conflicts") or []
        validation = analysis.get("validation") or {}
        lost = analysis.get("lost_cells") or []
        mappings = analysis.get("field_mappings") or []
        changed = analysis.get("changed_fields") or []
        summary["field_mappings"] += len(mappings)
        summary["type_conversions"] += sum(1 for c in changed if c.get("kind") == "type_changed")
        summary["dropped_fields"] += sum(1 for m in mappings if m.get("drop"))
        summary["formula_resets"] += sum(1 for c in conflicts if c.get("type") == "formula_reset")
        summary["conflicts"] += len(conflicts)
        summary["validation_errors"] += int(validation.get("error_count") or 0)
        summary["lost_cells"] += len(lost)
        estimated_cells += int(analysis.get("cells_preview_count") or 0)
        if analysis.get("can_migrate"):
            status = "migratable"
            summary["migratable"] += 1
        elif conflicts or validation.get("error_count") or lost:
            status = "blocked"
            summary["blocked"] += 1
        else:
            status = "needs_manual"
            summary["needs_manual"] += 1
        items.append({
            "document_id": doc.id, "title": doc.title, "version": doc.version,
            "status": status, "can_migrate": bool(analysis.get("can_migrate")),
            "source_template_id": analysis.get("source_template_id"),
            "source_template_version_id": analysis.get("source_template_version_id"),
            "target_template_version_id": target.id,
            "added_fields": analysis.get("added_fields") or [],
            "removed_fields": analysis.get("removed_fields") or [],
            "changed_fields": analysis.get("changed_fields") or [],
            "conflicts": conflicts,
            "errors": analysis.get("errors") or [],
            "lost_cells": lost,
            "validation": validation,
            "rules": analysis.get("rules"),
            "layout": analysis.get("layout"),
        })
    summary["estimated_cells"] = estimated_cells
    summary["estimated_seconds"] = max(1, round(len(docs) * 0.25 + estimated_cells / 5000, 1))
    summary["estimated_storage_bytes"] = len(docs) * 8192
    target_tpl = db.get(Template, target.template_id)
    eligibility = {
        "project_type": project.project_type,
        "source_document_types": sorted({
            (db.get(Template, d.template_id).document_type if db.get(Template, d.template_id) else "")
            for d in docs}),
        "target_project_type": target_tpl.project_type if target_tpl else "",
        "target_document_type": target_tpl.document_type if target_tpl else "",
        "cross_template": any(d.template_id != target.template_id for d in docs),
        "warnings": [],
    }
    if project.project_type and target_tpl and target_tpl.project_type and project.project_type != target_tpl.project_type:
        eligibility["warnings"].append("工程类型与目标模板适用工程类型不一致，请确认迁移资格")
    summary["eligibility"] = eligibility
    return {"project_id": project_id, "target_template_version_id": target.id,
            "summary": summary, "items": items}


def create_job(db: Session, user, project_id: str, target_version_id: str,
               document_ids: list[str] | None, mapping: dict | None,
               idempotency_key: str | None = None, timeout_seconds: int = 1800,
               request=None) -> MigrationJob:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    if idempotency_key:
        existing = db.execute(select(MigrationJob).where(
            MigrationJob.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            if existing.project_id != project_id:
                err(409, "IDEMPOTENCY_KEY_CONFLICT", "幂等键已被其他工程使用")
            if existing.target_template_version_id != target_version_id:
                err(409, "IDEMPOTENCY_KEY_CONFLICT", "幂等键已用于不同的目标版本")
            return existing
    target = db.get(TemplateVersion, target_version_id)
    if not target or target.status not in {"published", "active"}:
        err(404, "TARGET_VERSION_UNAVAILABLE", "目标模板版本未发布")
    from app.services.template_service import can_view_template
    target_tpl = db.get(Template, target.template_id)
    if not target_tpl or not can_view_template(target_tpl, user, db):
        # 不泄露私有模板/版本是否存在。
        err(404, "TARGET_VERSION_UNAVAILABLE", "目标模板版本未发布")
    docs = _load_documents(db, project_id, document_ids)
    if document_ids and len(docs) != len(set(document_ids)):
        err(404, "DOCUMENT_NOT_FOUND", "部分资料不存在或不属于该项目")
    if not docs:
        err(422, "NO_DOCUMENTS", "没有可迁移的资料")
    if len(docs) > MAX_JOB_DOCUMENTS:
        err(422, "BATCH_TOO_LARGE", f"单个任务最多 {MAX_JOB_DOCUMENTS} 份资料")
    job = MigrationJob(
        project_id=project_id, target_template_version_id=target_version_id,
        mapping=mapping or {}, status="queued", idempotency_key=idempotency_key,
        total_count=len(docs), timeout_seconds=max(30, min(timeout_seconds, 86400)),
        created_by=user.id,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.execute(select(MigrationJob).where(
            MigrationJob.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            return existing
        err(409, "MIGRATION_JOB_CONFLICT", "迁移任务创建冲突，请重试")
    for doc in docs:
        db.add(MigrationJobItem(
            job_id=job.id, document_id=doc.id, document_version=doc.version,
            status="pending",
        ))
    record_audit(db, request, "migration.job_create", "migration_job", job.id, project_id,
                 summary={"target_version": target_version_id, "total": len(docs),
                          "idempotency_key": idempotency_key})
    db.commit()
    db.refresh(job)
    return job


def _claim_job(db: Session, job_id: str) -> MigrationJob | None:
    job = db.get(MigrationJob, job_id)
    if not job:
        err(404, "MIGRATION_JOB_NOT_FOUND", "迁移任务不存在")
    now = _now()
    stale_before = now - timedelta(seconds=job.timeout_seconds or 1800)
    result = db.execute(
        update(MigrationJob).where(
            MigrationJob.id == job_id,
            MigrationJob.cancel_requested.is_(False),
            or_(
                MigrationJob.status.in_(["queued", "failed", "partial_failed"]),
                and_(MigrationJob.status == "running",
                     or_(MigrationJob.heartbeat_at.is_(None),
                         MigrationJob.heartbeat_at < stale_before)),
            ),
        ).values(status="running", started_at=func.coalesce(MigrationJob.started_at, now),
                 heartbeat_at=now, attempts=MigrationJob.attempts + 1,
                 finished_at=None, error="")
    )
    if result.rowcount == 0:
        db.rollback()
        return None
    db.commit()
    db.refresh(job)
    return job


def _refresh_counts(db: Session, job: MigrationJob) -> None:
    counts = dict(db.execute(
        select(MigrationJobItem.status, func.count(MigrationJobItem.id))
        .where(MigrationJobItem.job_id == job.id)
        .group_by(MigrationJobItem.status)).all())
    job.succeeded_count = counts.get("succeeded", 0)
    job.failed_count = counts.get("failed", 0)
    job.skipped_count = counts.get("skipped", 0)
    job.conflict_count = counts.get("conflict", 0)
    job.cancelled_count = counts.get("cancelled", 0)
    processed = sum(counts.values()) - counts.get("pending", 0) - counts.get("running", 0)
    job.progress = int(round(processed * 100 / job.total_count)) if job.total_count else 100
    job.result_summary = {
        "total": job.total_count, "succeeded": job.succeeded_count,
        "failed": job.failed_count, "skipped": job.skipped_count,
        "conflict": job.conflict_count, "cancelled": job.cancelled_count,
        "pending": counts.get("pending", 0), "running": counts.get("running", 0),
    }
    db.add(job)


def execute_job(job_id: str) -> MigrationJob:
    """执行/接管任务；每个资料使用独立事务，失败隔离，可重入。"""
    db = SessionLocal()
    try:
        job = _claim_job(db, job_id)
        if job is None:
            return db.get(MigrationJob, job_id)
        # 任务可能长时间排队后才执行：按当前成员/组织/项目状态二次校验。
        if not guard_job(db, job, capability="edit"):
            return job
        claimer = db.get(MigrationJob, job_id)
        item_ids = list(db.execute(
            select(MigrationJobItem.id).where(
                MigrationJobItem.job_id == job_id,
                MigrationJobItem.status.in_(["pending", "running"]))
            .order_by(MigrationJobItem.created_at)).scalars())
    finally:
        db.close()

    for item_id in item_ids:
        session = SessionLocal()
        try:
            job = session.get(MigrationJob, job_id)
            if not job or job.cancel_requested:
                if job and job.cancel_requested:
                    session.execute(update(MigrationJobItem).where(
                        MigrationJobItem.job_id == job_id,
                        MigrationJobItem.status.in_(["pending", "running"]),
                    ).values(status="cancelled", finished_at=_now()))
                    _refresh_counts(session, job)
                    job.status = "cancelled"
                    job.finished_at = _now()
                    session.commit()
                break
            if job.status == "cancelled":
                break
            if (job.started_at and _now() > job.started_at + timedelta(
                    seconds=job.timeout_seconds or 1800)):
                job.status = "partial_failed"
                job.error = "任务执行超过时限，已停止并可恢复"
                job.finished_at = _now()
                session.commit()
                break
            claimed = session.execute(
                update(MigrationJobItem).where(
                    MigrationJobItem.id == item_id,
                    MigrationJobItem.status.in_(["pending", "running"]),
                    MigrationJobItem.attempt_count < MAX_ITEM_ATTEMPTS,
                ).values(status="running", attempt_count=MigrationJobItem.attempt_count + 1,
                         started_at=_now())
            )
            if claimed.rowcount == 0:
                session.rollback()
                continue
            session.commit()
            item = session.get(MigrationJobItem, item_id)
            if item is None:
                # 资料/明细在任务执行中被级联删除：跳过，不让整单崩溃。
                session.rollback()
                continue
            doc = session.get(Document, item.document_id)
            if not doc:
                item.status = "failed"
                item.error_code = "DOCUMENT_NOT_FOUND"
                item.error_message = "资料已删除"
                item.finished_at = _now()
                session.add(item)
            elif doc.template_version_id == job.target_template_version_id:
                item.status = "skipped"
                item.result = {"reason": "already_current"}
                item.finished_at = _now()
                session.add(item)
            elif doc.version != item.document_version:
                item.status = "conflict"
                item.error_code = "VERSION_CONFLICT"
                item.error_message = (
                    f"资料版本已从 {item.document_version} 变为 {doc.version}，请重新评估")
                item.finished_at = _now()
                session.add(item)
            else:
                # 资料迁移会写入新版本；写入前再次确认创建者仍具备当前租户权限。
                if not guard_job(session, job, capability="edit"):
                    break
                user = session.get(User, job.created_by)
                try:
                    migration = migration_service.run(
                        session, user, doc, job.target_template_version_id,
                        job.mapping, item.document_version,
                        f"批量迁移任务 {job.id}", request=None)
                    current = session.get(MigrationJob, job_id)
                    if current and current.cancel_requested:
                        # 取消与最后一项完成竞争：以取消请求为准，不把已取消任务翻成成功。
                        item.status = "cancelled"
                        item.result = {"migration_id": migration.id, "cancelled": True}
                    else:
                        item.status = "succeeded"
                        item.result = {
                            "migration_id": migration.id,
                            "target_template_version_id": migration.target_template_version_id,
                            "target_data_version": migration.target_data_version,
                        }
                    item.finished_at = _now()
                    session.add(item)
                except ApiError as exc:
                    session.rollback()
                    item = session.get(MigrationJobItem, item_id)
                    item.status = "conflict" if exc.code in {
                        "VERSION_CONFLICT", "MIGRATION_ALREADY_APPLIED",
                        "SOURCE_VERSION_CHANGED"} else "failed"
                    item.error_code = exc.code
                    item.error_message = exc.message[:2000]
                    item.finished_at = _now()
                    session.add(item)
                except Exception as exc:  # noqa: BLE001 - 失败隔离，记录类型不泄漏敏感信息
                    session.rollback()
                    item = session.get(MigrationJobItem, item_id)
                    item.status = "failed"
                    item.error_code = "MIGRATION_ITEM_ERROR"
                    item.error_message = f"{type(exc).__name__}"
                    item.finished_at = _now()
                    session.add(item)
            job = session.get(MigrationJob, job_id)
            session.flush()
            _refresh_counts(session, job)
            job.heartbeat_at = _now()
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            try:
                job = session.get(MigrationJob, job_id)
                if job:
                    job.status = "failed"
                    job.error = "任务执行器异常，可重试恢复"
                    job.finished_at = _now()
                    session.commit()
            except Exception:  # noqa: BLE001
                session.rollback()
        finally:
            session.close()

    final = SessionLocal()
    try:
        job = final.get(MigrationJob, job_id)
        if not job:
            return None
        if job.status == "running":
            _refresh_counts(final, job)
            pending = final.execute(select(func.count(MigrationJobItem.id)).where(
                MigrationJobItem.job_id == job_id,
                MigrationJobItem.status.in_(["pending", "running"]))).scalar_one()
            if job.cancel_requested:
                job.status = "cancelled"
            elif pending:
                job.status = "partial_failed"
                job.error = "存在未完成资料，可重试或恢复"
            elif job.failed_count or job.conflict_count:
                job.status = "partial_failed" if job.succeeded_count else "failed"
            else:
                job.status = "completed"
            job.finished_at = _now()
            final.commit()
        final.refresh(job)
        return job
    finally:
        final.close()


def retry_job(db: Session, user, job_id: str, request=None) -> MigrationJob:
    from app.core.config import settings
    job = db.get(MigrationJob, job_id)
    if not job:
        err(404, "MIGRATION_JOB_NOT_FOUND", "迁移任务不存在")
    project = check_project_access(db, user, job.project_id, "editor")
    check_project_writable(project, user)
    if (job.status == "running" and job.heartbeat_at
            and job.heartbeat_at > _now() - timedelta(minutes=settings.JOB_STALE_MINUTES)):
        err(409, "JOB_RUNNING", "任务正在执行，不能重试")
    items = db.execute(select(MigrationJobItem).where(
        MigrationJobItem.job_id == job.id,
        MigrationJobItem.status.in_(["failed", "conflict", "cancelled", "running"]))).scalars().all()
    retried = 0
    exhausted = 0
    for item in items:
        if item.attempt_count >= MAX_ITEM_ATTEMPTS:
            # 单个毒项不阻断其他资料的重试；保留其失败状态，统计中可见。
            exhausted += 1
            continue
        item.status = "pending"
        item.error_code = ""
        item.error_message = ""
        item.finished_at = None
        db.add(item)
        retried += 1
    if retried == 0:
        err(409, "RETRY_EXHAUSTED", "没有可重试的资料（均已达到重试上限）")
    job.status = "queued"
    job.cancel_requested = False
    job.finished_at = None
    job.error = ""
    db.add(job)
    record_audit(db, request, "migration.job_retry", "migration_job", job.id,
                 job.project_id, summary={"retried": retried, "exhausted": exhausted})
    db.commit()
    db.refresh(job)
    return job


def cancel_job(db: Session, user, job_id: str, request=None) -> MigrationJob:
    job = db.get(MigrationJob, job_id)
    if not job:
        err(404, "MIGRATION_JOB_NOT_FOUND", "迁移任务不存在")
    project = check_project_access(db, user, job.project_id, "editor")
    check_project_writable(project, user)
    if job.status in {"completed", "failed"}:
        err(409, "JOB_FINISHED", "任务已结束，不能取消")
    job.cancel_requested = True
    if job.status in {"queued", "partial_failed"}:
        job.status = "cancelled"
        job.finished_at = _now()
        db.execute(update(MigrationJobItem).where(
            MigrationJobItem.job_id == job.id,
            MigrationJobItem.status.in_(["pending", "running"]),
        ).values(status="cancelled", finished_at=_now()))
    db.add(job)
    _refresh_counts(db, job)
    record_audit(db, request, "migration.job_cancel", "migration_job", job.id,
                 job.project_id)
    db.commit()
    db.refresh(job)
    return job


def job_detail(db: Session, job: MigrationJob, item_page: int = 1,
               item_page_size: int = 50) -> dict:
    total = db.execute(select(func.count(MigrationJobItem.id)).where(
        MigrationJobItem.job_id == job.id)).scalar_one()
    items = db.execute(select(MigrationJobItem).where(
        MigrationJobItem.job_id == job.id)
        .order_by(MigrationJobItem.created_at)
        .offset((item_page - 1) * item_page_size).limit(item_page_size)).scalars().all()
    docs = {d.id: d for d in db.execute(select(Document).where(
        Document.id.in_([i.document_id for i in items]))).scalars().all()}
    return {
        "job": {
            "id": job.id, "project_id": job.project_id,
            "target_template_version_id": job.target_template_version_id,
            "status": job.status, "progress": job.progress,
            "total_count": job.total_count, "succeeded_count": job.succeeded_count,
            "failed_count": job.failed_count, "skipped_count": job.skipped_count,
            "conflict_count": job.conflict_count, "cancelled_count": job.cancelled_count,
            "attempts": job.attempts, "cancel_requested": job.cancel_requested,
            "error": job.error, "result_summary": job.result_summary,
            "created_by": job.created_by, "created_at": job.created_at,
            "started_at": job.started_at, "finished_at": job.finished_at,
            "heartbeat_at": job.heartbeat_at,
        },
        "items": [{
            "id": i.id, "document_id": i.document_id,
            "document_title": docs[i.document_id].title if i.document_id in docs else "",
            "document_version": i.document_version, "status": i.status,
            "attempt_count": i.attempt_count, "error_code": i.error_code,
            "error_message": i.error_message, "result": i.result,
            "started_at": i.started_at, "finished_at": i.finished_at,
        } for i in items],
        "item_total": total, "item_page": item_page, "item_page_size": item_page_size,
    }


def stale_jobs(db: Session) -> list[MigrationJob]:
    from app.core.config import settings
    now = _now()
    cutoff = now - timedelta(minutes=settings.JOB_STALE_MINUTES)
    return list(db.execute(select(MigrationJob).where(
        MigrationJob.status.in_(["queued", "running"]),
        or_(MigrationJob.heartbeat_at.is_(None),
            MigrationJob.heartbeat_at < cutoff))).scalars())


def requeue_stale(db: Session, job_id: str) -> bool:
    """原子地把长期无心跳的任务重新排队，保证多实例 recover 只有一个成功。"""
    from app.core.config import settings
    now = _now()
    cutoff = now - timedelta(minutes=settings.JOB_STALE_MINUTES)
    result = db.execute(update(MigrationJob).where(
        MigrationJob.id == job_id,
        MigrationJob.status.in_(["queued", "running"]),
        MigrationJob.cancel_requested.is_(False),
        or_(MigrationJob.heartbeat_at.is_(None),
            MigrationJob.heartbeat_at < cutoff),
    ).values(status="queued", heartbeat_at=now, error=""))
    db.commit()
    return result.rowcount == 1
