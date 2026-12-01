from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.audit import AuditLog
from app.schemas.audit import AuditLogOut
from app.schemas.common import Page
from app.services.permission import check_project_access

router = APIRouter(tags=["审计"])


@router.get("/projects/{project_id}/audit-logs", response_model=Page[AuditLogOut], summary="项目操作审计日志")
def list_audit_logs(
    project_id: str,
    action: Optional[str] = None,
    page: int = 1, page_size: int = 20,
    db: Session = Depends(get_db), user=Depends(get_current_user),
):
    check_project_access(db, user, project_id)
    q = select(AuditLog).where(AuditLog.project_id == project_id)
    if action:
        q = q.where(AuditLog.action.like(f"%{action}%"))
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.order_by(AuditLog.created_at.desc()).offset((page-1)*page_size).limit(page_size)).scalars().all()
    return Page(items=[AuditLogOut.model_validate(r) for r in rows], total=total,
                page=page, page_size=page_size, pages=(total+page_size-1)//page_size)
