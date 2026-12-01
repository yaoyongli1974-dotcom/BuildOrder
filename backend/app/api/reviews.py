from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_system_admin
from app.core.errors import err
from app.models.review import TemplateReview
from app.models.template import Template
from app.services import review_service
from app.services.template_service import can_view_template

router = APIRouter(tags=["模板审核"])


class SubmitReviewIn(BaseModel):
    version_id: str
    reviewer_ids: list[str] = Field(min_length=1, max_length=20)
    mode: str = Field(default="parallel", pattern="^(single|parallel|sequential)$")
    required_approvals: int = Field(default=1, ge=1, le=20)
    due_hours: Optional[int] = Field(default=None, ge=1, le=720)


class DecisionIn(BaseModel):
    action: str = Field(pattern="^(approve|return|reject)$")
    comment: str = Field(default="", max_length=4000)
    force: bool = False


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=1000)


@router.post("/templates/{template_id}/reviews", status_code=201, summary="提交模板审核")
def submit_review(template_id: str, payload: SubmitReviewIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    tpl = db.get(Template, template_id)
    if not tpl or not can_view_template(tpl, user, db):
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    return review_service.submit_review(
        db, user, tpl, payload.version_id, payload.reviewer_ids, payload.mode,
        payload.required_approvals, payload.due_hours, request)


@router.get("/templates/{template_id}/reviews", summary="模板审核历史")
def list_reviews(template_id: str, db: Session = Depends(get_db),
                 user=Depends(get_current_user)):
    tpl = db.get(Template, template_id)
    if not tpl or not can_view_template(tpl, user, db):
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    return review_service.list_template_reviews(db, tpl)


@router.get("/reviews/tasks", summary="我的待办/已办审核任务")
def my_tasks(scope: str = "pending", db: Session = Depends(get_db),
             user=Depends(get_current_user)):
    if scope not in {"pending", "done"}:
        err(422, "INVALID_SCOPE", "scope 只能为 pending 或 done")
    return review_service.list_tasks(db, user, scope)


@router.get("/reviews/{review_id}", summary="审核详情（含意见与步骤）")
def get_review(review_id: str, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    review = db.get(TemplateReview, review_id)
    if not review:
        err(404, "REVIEW_NOT_FOUND", "审核流程不存在")
    if not review_service.can_view_review(db, user, review):
        err(403, "REVIEW_FORBIDDEN", "无权查看该审核流程")
    return review_service.get_review(db, review_id)


@router.post("/reviews/{review_id}/decision", summary="审核决定（通过/退回/拒绝）")
def decide_review(review_id: str, payload: DecisionIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return review_service.decide_review(
        db, user, review_id, payload.action, payload.comment, payload.force, request)


@router.post("/reviews/{review_id}/withdraw", summary="撤回审核申请")
def withdraw_review(review_id: str, payload: ReasonIn, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    return review_service.withdraw_review(db, user, review_id, payload.reason, request)


@router.post("/reviews/{review_id}/cancel", summary="管理员取消审批")
def cancel_review(review_id: str, payload: ReasonIn, request: Request,
                  db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    return review_service.cancel_review(db, admin, review_id, payload.reason, request)


@router.post("/reviews/expire-overdue", summary="处理超时审核（管理员）")
def expire_overdue(request: Request, db: Session = Depends(get_db),
                   admin=Depends(require_system_admin)):
    count = review_service.expire_overdue(db, request, admin.id)
    return {"expired": count}
