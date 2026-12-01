from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import err
from app.models.migration_job import StorageIntegrityReport
from app.services import integrity_service
from app.services.permission import check_project_access

router = APIRouter(prefix="/storage/integrity", tags=["文件可靠性"])


class OrphanDeleteIn(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=200)


@router.post("/check", status_code=201, summary="执行文件完整性巡检（缺失/孤儿/大小/Hash）")
def run_check(project_id: Optional[str] = None, request: Request = None,
              db: Session = Depends(get_db), user=Depends(get_current_user)):
    report = integrity_service.run_check(db, user, project_id, request)
    return integrity_service.report_detail(report)


@router.get("/reports", summary="完整性巡检报告列表")
def list_reports(project_id: Optional[str] = None, limit: int = 20,
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    return integrity_service.list_reports(db, user, project_id, limit)


@router.get("/reports/{report_id}", summary="完整性巡检报告详情")
def get_report(report_id: str, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    report = db.get(StorageIntegrityReport, report_id)
    if not report:
        err(404, "STORAGE_REPORT_NOT_FOUND", "完整性报告不存在")
    if report.project_id:
        check_project_access(db, user, report.project_id)
    elif user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可查看全局巡检报告")
    return integrity_service.report_detail(report)


@router.post("/reports/{report_id}/delete-orphans", summary="清理报告确认的孤儿文件")
def delete_orphans(report_id: str, payload: OrphanDeleteIn, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    return integrity_service.delete_orphans(db, user, report_id, payload.paths, request)


@router.post("/reports/{report_id}/repair-missing", summary="标记缺失附件（不伪造数据）")
def repair_missing(report_id: str, request: Request, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return integrity_service.repair_missing(db, user, report_id, request)
