"""批量资料生成任务：持久化、幂等、失败隔离、部分失败重试与恢复。"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.database import SessionLocal
from app.core.errors import err
from app.models.document import Document, DocumentData, DocumentVersion
from app.models.product import GenerationJob, GenerationJobItem
from app.models.project import Project
from app.models.template import Template, TemplateVersion
from app.models.user import User
from app.services.document_service import compute_autofill, compute_formula_state, _initial_data
from app.services.formula_graph import canonical_json as _canonical, formula_context
from app.services.table_layout_service import resolve_layout
from app.services.permission import check_project_access, check_project_writable
from app.services.tenant_guard import guard_job

MAX_GENERATION = 200
MAX_ATTEMPTS = 3
STALE_SECONDS = 600


def _view_version(db: Session, user, version_id: str) -> tuple[TemplateVersion, Template]:
    ver = db.get(TemplateVersion, version_id)
    if not ver or ver.status not in {"published", "active"}:
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在或未发布")
    tpl = db.get(Template, ver.template_id)
    from app.services.template_service import can_view_template
    if not tpl or not can_view_template(tpl, user, db):
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在或未发布")
    return ver, tpl


def create_job(db: Session, user, project_id: str, payload, request=None) -> tuple[GenerationJob, bool]:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    if payload.count > MAX_GENERATION:
        err(422, "BATCH_TOO_LARGE", f"单次最多生成 {MAX_GENERATION} 份资料")
    ver, tpl = _view_version(db, user, payload.template_version_id)
    if payload.category_id:
        from app.models.document import DocumentCategory
        cat = db.get(DocumentCategory, payload.category_id)
        if not cat or cat.project_id != project_id:
            err(400, "INVALID_CATEGORY", "资料目录不属于该项目")
    source_snapshot = None
    if payload.copy_from_document_id:
        src = db.get(Document, payload.copy_from_document_id)
        if not src or src.project_id != project_id:
            err(404, "DOCUMENT_NOT_FOUND", "参考资料不存在或不属于当前工程")
        src_dd = db.execute(select(DocumentData).where(
            DocumentData.document_id == src.id)).scalar_one_or_none()
        source_snapshot = {
            "document_id": src.id, "version": src.version,
            "data": (src_dd.data if src_dd else {}) or {},
            "cells": (src_dd.cells if src_dd else {}) or {},
            "template_version_id": src.template_version_id,
        }
    key = payload.idempotency_key
    if key:
        existing = db.execute(select(GenerationJob).where(
            GenerationJob.idempotency_key == key)).scalar_one_or_none()
        if existing:
            return existing, False
    options = {
        "count": payload.count, "title_prefix": payload.title_prefix or tpl.template_name,
        "title_start": payload.title_start, "common_data": payload.common_data,
        "copy_from": source_snapshot, "template_name": tpl.template_name,
    }
    job = GenerationJob(
        project_id=project_id, template_version_id=ver.id, category_id=payload.category_id,
        structure_node_id=payload.structure_node_id, status="queued",
        idempotency_key=key, options=options, total_count=payload.count,
        created_by=user.id, timeout_seconds=1800,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.execute(select(GenerationJob).where(
            GenerationJob.idempotency_key == key)).scalar_one()
        return existing, False
    prefix = payload.title_prefix or tpl.template_name
    for i in range(payload.count):
        db.add(GenerationJobItem(
            job_id=job.id, title=f"{prefix}{payload.title_start + i}", status="pending"))
    record_audit(db, request, "generation.create", "generation_job", job.id, project_id,
                 {"template_version": ver.id, "count": payload.count})
    db.commit()
    db.refresh(job)
    return job, True


def _create_one(db: Session, job: GenerationJob, item: GenerationJobItem) -> Document:
    project = db.get(Project, job.project_id)
    user = db.get(User, job.created_by)
    if project is None:
        err(404, "PROJECT_NOT_FOUND", "工程不存在")
    check_project_writable(project, user)
    ver = db.get(TemplateVersion, job.template_version_id)
    if not ver:
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在")
    node = None
    if job.structure_node_id:
        from app.models.structure import StructureNode
        node = db.get(StructureNode, job.structure_node_id)
    computed = compute_autofill(project, node, ver)
    options = job.options or {}
    copy = options.get("copy_from")
    data = _initial_data(ver, computed)
    cells: dict = {}
    if copy:
        data.update(copy.get("data") or {})
        cells = dict(copy.get("cells") or {})
    for k, v in computed.items():
        data[k] = v
    data.update(options.get("common_data") or {})
    doc = Document(
        project_id=project.id, category_id=job.category_id, template_id=ver.template_id,
        template_version_id=ver.id, structure_node_id=job.structure_node_id,
        title=item.title, code="", status="draft", version=1,
        created_by=job.created_by, updated_by=job.created_by,
    )
    db.add(doc)
    db.flush()
    formulas, results, errors = compute_formula_state(ver, data, cells)
    layout = resolve_layout(ver.table_layout, data)
    context = formula_context(ver.id, formulas, layout["rows"], layout["cols"],
                              _canonical(ver.validation_rules or {}))
    db.add(DocumentData(
        document_id=doc.id, data=data, cells=cells, computed=computed,
        formula_results=results, formula_errors=errors, formula_context=context,
        formula_cache={"mode": "full", "context": context, "engine": "1.4.0"},
    ))
    db.add(DocumentVersion(
        document_id=doc.id, version=1, data=data, cells=cells, computed=computed,
        formula_results=results, formula_errors=errors,
        template_version_id=ver.id, reason="批量生成", change_summary="批量生成初始版本",
        created_by=job.created_by,
    ))
    return doc


def run_job(job_id: str) -> None:
    """后台执行器：每个明细独立事务，失败隔离并持久化。"""
    db = SessionLocal()
    try:
        claimed = db.execute(update(GenerationJob).where(
            GenerationJob.id == job_id, GenerationJob.status == "queued").values(
            status="running", started_at=utcnow(), heartbeat_at=utcnow())).rowcount
        db.commit()
        if not claimed:
            return
        job = db.get(GenerationJob, job_id)
        # 入队后成员移除/角色下调/组织禁用/项目归档都不得继续写入资料。
        if not guard_job(db, job, capability="edit"):
            return
        items = db.execute(select(GenerationJobItem).where(
            GenerationJobItem.job_id == job_id,
            GenerationJobItem.status.in_(["pending", "failed"]))).scalars().all()
        item_ids = [i.id for i in items]
    finally:
        db.close()

    for item_id in item_ids:
        db = SessionLocal()
        try:
            job = db.get(GenerationJob, job_id)
            item = db.get(GenerationJobItem, item_id)
            if not job or not item or item.status not in {"pending", "failed"}:
                continue
            if item.attempt_count >= MAX_ATTEMPTS:
                item.status = "failed"
                item.error_code = "MAX_ATTEMPTS"
                item.error_message = "超过最大重试次数"
                db.add(item)
                db.commit()
                continue
            # 每一项写入前都复核当前租户身份，避免长任务执行中途被撤权后继续落库。
            if not guard_job(db, job, capability="edit"):
                return
            item.status = "running"
            item.attempt_count += 1
            item.started_at = utcnow()
            db.add(item)
            db.commit()
            doc = _create_one(db, job, item)
            item.document_id = doc.id
            item.status = "succeeded"
            item.error_code = ""
            item.error_message = ""
            item.result = {"document_id": doc.id, "title": doc.title}
            item.finished_at = utcnow()
            db.add(item)
            db.commit()
        except Exception as exc:  # noqa: BLE001 - 单项失败不得中断整批
            db.rollback()
            item = db.get(GenerationJobItem, item_id)
            if item:
                item.status = "failed"
                item.error_code = getattr(exc, "code", "GENERATION_ITEM_FAILED")
                item.error_message = str(getattr(exc, "message", str(exc)))[:500]
                item.finished_at = utcnow()
                db.add(item)
                db.commit()
        finally:
            db.close()

    db = SessionLocal()
    try:
        job = db.get(GenerationJob, job_id)
        if not job:
            return
        counts = dict(db.execute(select(
            GenerationJobItem.status, func.count(GenerationJobItem.id)).where(
            GenerationJobItem.job_id == job_id).group_by(GenerationJobItem.status)).all())
        job.succeeded_count = counts.get("succeeded", 0)
        job.failed_count = counts.get("failed", 0)
        job.skipped_count = counts.get("skipped", 0)
        job.progress = int((job.succeeded_count + job.failed_count + job.skipped_count) * 100
                           / max(1, job.total_count))
        job.status = ("completed" if job.failed_count == 0
                      else "partial_failed" if job.succeeded_count else "failed")
        job.finished_at = utcnow()
        job.heartbeat_at = utcnow()
        db.add(job)
        db.commit()
    finally:
        db.close()


def list_jobs(db: Session, user, project_id: str, limit: int = 50) -> list[GenerationJob]:
    check_project_access(db, user, project_id, "viewer")
    return list(db.execute(select(GenerationJob).where(
        GenerationJob.project_id == project_id).order_by(
        GenerationJob.created_at.desc()).limit(min(limit, 100))).scalars().all())


def get_job(db: Session, user, project_id: str, job_id: str) -> tuple[GenerationJob, list[GenerationJobItem]]:
    check_project_access(db, user, project_id, "viewer")
    job = db.get(GenerationJob, job_id)
    if not job or job.project_id != project_id:
        err(404, "GENERATION_JOB_NOT_FOUND", "批量生成任务不存在")
    items = db.execute(select(GenerationJobItem).where(
        GenerationJobItem.job_id == job_id).order_by(GenerationJobItem.created_at)).scalars().all()
    return job, list(items)


def retry_failed(db: Session, user, project_id: str, job_id: str, request=None) -> GenerationJob:
    job, items = get_job(db, user, project_id, job_id)
    check_project_access(db, user, project_id, "editor")
    if job.status == "running":
        err(409, "JOB_RUNNING", "任务正在执行，不能重试")
    retryable = [i for i in items if i.status == "failed" and i.attempt_count < MAX_ATTEMPTS]
    if not retryable:
        err(422, "NOTHING_TO_RETRY", "没有可重试的失败明细")
    for item in retryable:
        item.status = "pending"
        item.error_code = ""
        item.error_message = ""
        db.add(item)
    job.status = "queued"
    job.finished_at = None
    db.add(job)
    record_audit(db, request, "generation.retry", "generation_job", job.id, project_id,
                 {"retry_count": len(retryable)})
    db.commit()
    db.refresh(job)
    return job


def recover_stale(db: Session, job_id: str) -> GenerationJob | None:
    job = db.get(GenerationJob, job_id)
    if not job or job.status != "running":
        return None
    cutoff = utcnow() - timedelta(seconds=STALE_SECONDS)
    if job.heartbeat_at and job.heartbeat_at > cutoff:
        return None
    result = db.execute(update(GenerationJob).where(
        GenerationJob.id == job_id, GenerationJob.status == "running").values(
        status="queued", heartbeat_at=None)).rowcount
    for item in db.execute(select(GenerationJobItem).where(
            GenerationJobItem.job_id == job_id,
            GenerationJobItem.status == "running")).scalars():
        item.status = "pending"
        db.add(item)
    db.commit()
    return db.get(GenerationJob, job_id) if result else None
