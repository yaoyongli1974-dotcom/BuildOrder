from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_system_admin
from app.core import metrics
from app.services import alert_service, migration_job_service

router = APIRouter(prefix="/ops", tags=["生产运维"])


@router.get("/alerts", summary="运行告警评估")
def alerts(db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    return {"alerts": alert_service.evaluate_alerts(db)}


@router.get("/metrics", summary="指标快照（JSON）")
def metrics_snapshot(admin=Depends(require_system_admin)):
    return metrics.snapshot()


@router.post("/jobs/recover", summary="接管长期无心跳的迁移任务")
def recover_jobs(background_tasks: BackgroundTasks, db: Session = Depends(get_db),
                 admin=Depends(require_system_admin)):
    jobs = migration_job_service.stale_jobs(db)
    # 只有原子 requeue 成功的任务才计入 recovered，避免多个实例重复接管/虚假报告。
    ids = [job.id for job in jobs if migration_job_service.requeue_stale(db, job.id)]
    for job_id in ids:
        background_tasks.add_task(migration_job_service.execute_job, job_id)
    return {"recovered": ids, "count": len(ids)}
