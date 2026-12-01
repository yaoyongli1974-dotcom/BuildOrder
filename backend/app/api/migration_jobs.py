from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import err
from app.models.migration_job import MigrationJob
from app.models.project import Project
from app.services import migration_job_service
from app.services.permission import check_project_access, check_project_writable

router = APIRouter(tags=["批量迁移"])


class BatchAssessIn(BaseModel):
    target_template_version_id: str
    document_ids: Optional[list[str]] = Field(default=None, max_length=500)
    mapping: dict = Field(default_factory=dict)


class JobCreateIn(BatchAssessIn):
    idempotency_key: Optional[str] = Field(default=None, max_length=120)
    timeout_seconds: int = Field(default=1800, ge=30, le=86400)
    auto_start: bool = True


@router.post("/projects/{project_id}/migrations/assess", summary="批量迁移只读评估")
def assess(project_id: str, payload: BatchAssessIn, db: Session = Depends(get_db),
           user=Depends(get_current_user)):
    return migration_job_service.assess_batch(
        db, user, project_id, payload.target_template_version_id,
        payload.document_ids, payload.mapping)


@router.post("/projects/{project_id}/migration-jobs", status_code=201, summary="创建批量迁移任务")
def create_job(project_id: str, payload: JobCreateIn, request: Request,
               background_tasks: BackgroundTasks, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    job = migration_job_service.create_job(
        db, user, project_id, payload.target_template_version_id,
        payload.document_ids, payload.mapping, payload.idempotency_key,
        payload.timeout_seconds, request)
    if payload.auto_start and job.status in {"queued", "failed", "partial_failed"}:
        background_tasks.add_task(migration_job_service.execute_job, job.id)
    return {"job": _job_dict(job)}


def _job_dict(job: MigrationJob) -> dict:
    return {
        "id": job.id, "project_id": job.project_id,
        "target_template_version_id": job.target_template_version_id,
        "status": job.status, "progress": job.progress,
        "total_count": job.total_count, "succeeded_count": job.succeeded_count,
        "failed_count": job.failed_count, "skipped_count": job.skipped_count,
        "conflict_count": job.conflict_count, "cancelled_count": job.cancelled_count,
        "cancel_requested": job.cancel_requested, "attempts": job.attempts,
        "idempotency_key": job.idempotency_key, "error": job.error,
        "result_summary": job.result_summary, "created_by": job.created_by,
        "created_at": job.created_at, "started_at": job.started_at,
        "finished_at": job.finished_at, "heartbeat_at": job.heartbeat_at,
    }


@router.get("/projects/{project_id}/migration-jobs", summary="工程批量迁移任务列表")
def list_jobs(project_id: str, db: Session = Depends(get_db),
              user=Depends(get_current_user)):
    check_project_access(db, user, project_id)
    rows = db.execute(select(MigrationJob).where(
        MigrationJob.project_id == project_id)
        .order_by(MigrationJob.created_at.desc()).limit(100)).scalars().all()
    return [_job_dict(job) for job in rows]


@router.get("/migration-jobs/{job_id}", summary="迁移任务详情与逐资料结果")
def get_job(job_id: str, item_page: int = 1, item_page_size: int = 50,
            db: Session = Depends(get_db), user=Depends(get_current_user)):
    job = db.get(MigrationJob, job_id)
    if not job:
        err(404, "MIGRATION_JOB_NOT_FOUND", "迁移任务不存在")
    check_project_access(db, user, job.project_id)
    item_page = max(1, item_page)
    item_page_size = max(1, min(item_page_size, 200))
    return migration_job_service.job_detail(db, job, item_page, item_page_size)


@router.post("/migration-jobs/{job_id}/run", summary="执行/恢复迁移任务")
def run_job(job_id: str, background: bool = False, db: Session = Depends(get_db),
            background_tasks: BackgroundTasks = None, user=Depends(get_current_user)):
    job = db.get(MigrationJob, job_id)
    if not job:
        err(404, "MIGRATION_JOB_NOT_FOUND", "迁移任务不存在")
    check_project_access(db, user, job.project_id, "editor")
    project = db.get(Project, job.project_id)
    check_project_writable(project, user)
    if background and background_tasks is not None:
        background_tasks.add_task(migration_job_service.execute_job, job.id)
        return {"job": _job_dict(job), "scheduled": True}
    result = migration_job_service.execute_job(job.id)
    return {"job": _job_dict(result)}


@router.post("/migration-jobs/{job_id}/retry", summary="重试失败/冲突资料")
def retry_job(job_id: str, request: Request, db: Session = Depends(get_db),
              user=Depends(get_current_user)):
    job = migration_job_service.retry_job(db, user, job_id, request)
    return {"job": _job_dict(job)}


@router.post("/migration-jobs/{job_id}/cancel", summary="取消迁移任务")
def cancel_job(job_id: str, request: Request, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    job = migration_job_service.cancel_job(db, user, job_id, request)
    return {"job": _job_dict(job)}
