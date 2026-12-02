"""v2.0 P3：资料完整性检查 API。"""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.product import QualityIssue, QualityRun
from app.schemas.product import QualityResultOut
from app.services import completeness_service
from app.services.permission import check_project_access

router = APIRouter(tags=["资料完整性"])


@router.post("/projects/{project_id}/completeness/check", response_model=QualityResultOut,
             summary="执行完整性检查")
def run_completeness(project_id: str, request: Request, plan_id: Optional[str] = None,
                     db: Session = Depends(get_db), user=Depends(get_current_user)):
    run = completeness_service.check_completeness(db, user, project_id, plan_id=plan_id,
                                                  request=request)
    issues = db.execute(
        select(QualityIssue).where(QualityIssue.run_id == run.id)
        .order_by(QualityIssue.created_at)
    ).scalars().all()
    return {"run": run, "issues": issues}


@router.get("/projects/{project_id}/completeness/runs", response_model=list,
            summary="完整性检查历史")
def list_completeness_runs(project_id: str, limit: int = 20,
                           db: Session = Depends(get_db), user=Depends(get_current_user)):
    check_project_access(db, user, project_id)
    rows = db.execute(
        select(QualityRun).where(
            QualityRun.project_id == project_id,
            QualityRun.rule_version == completeness_service.RULE_VERSION,
        ).order_by(QualityRun.created_at.desc()).limit(min(max(limit, 1), 100))
    ).scalars().all()
    return [
        {"id": r.id, "status": r.status, "error": r.error_count, "warning": r.warning_count,
         "info": r.info_count, "checked": r.checked_count, "summary": r.summary,
         "created_at": r.created_at, "finished_at": r.finished_at}
        for r in rows
    ]


@router.get("/projects/{project_id}/completeness/runs/{run_id}", response_model=QualityResultOut,
            summary="完整性检查详情")
def get_completeness_run(project_id: str, run_id: str,
                         db: Session = Depends(get_db), user=Depends(get_current_user)):
    check_project_access(db, user, project_id)
    run = db.get(QualityRun, run_id)
    if not run or run.project_id != project_id:
        from app.core.errors import err
        err(404, "RUN_NOT_FOUND", "完整性检查记录不存在")
    issues = db.execute(
        select(QualityIssue).where(QualityIssue.run_id == run.id)
        .order_by(QualityIssue.created_at)
    ).scalars().all()
    return {"run": run, "issues": issues}
