"""v2.0 P2：资料计划、计划项与「我的任务」API。"""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.plan import (
    ChangeLogOut, PlanGenerateIn, PlanGenerateOut, PlanItemDocumentIn, PlanItemDocumentOut,
    PlanItemOut, PlanItemPatch, PlanOut, PlanSummaryOut, PlanWaiveIn, TaskOut,
)
from app.services import plan_service

router = APIRouter(tags=["资料计划"])


@router.post("/projects/{project_id}/plans:generate", response_model=PlanGenerateOut,
             summary="生成资料计划（预览/提交）")
def generate_plan(project_id: str, payload: PlanGenerateIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan_service.generate(db, user, request, project_id, payload)


@router.get("/projects/{project_id}/plans", response_model=list[PlanOut], summary="计划列表")
def list_plans(project_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan_service.list_plans(db, user, project_id)


@router.get("/plans/{plan_id}", response_model=PlanOut, summary="计划详情")
def get_plan(plan_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan_service.get_plan(db, user, plan_id)


@router.get("/plans/{plan_id}/items", response_model=list[PlanItemOut], summary="计划项列表")
def list_items(plan_id: str, status: str = "", professional: str = "", node_id: str = "",
               owner_id: str = "", due_before: Optional[str] = None, keyword: str = "",
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    from datetime import date
    parsed = date.fromisoformat(due_before) if due_before else None
    return plan_service.list_items(
        db, user, plan_id, status=status, professional=professional, node_id=node_id,
        owner_id=owner_id, due_before=parsed, keyword=keyword)


@router.patch("/plan-items/{item_id}", response_model=PlanItemOut, summary="调整计划项")
def update_item(item_id: str, payload: PlanItemPatch, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan_service.update_item(db, user, request, item_id, payload)


@router.post("/plan-items/{item_id}:waive", response_model=PlanItemOut, summary="豁免计划项")
def waive_item(item_id: str, payload: PlanWaiveIn, request: Request,
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.schemas.plan import PlanItemPatch as _Patch
    patch = _Patch(status="waived", reason=payload.reason)
    return plan_service.update_item(db, user, request, item_id, patch)


@router.get("/plans/{plan_id}/summary", response_model=PlanSummaryOut, summary="计划完成情况")
def plan_summary(plan_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan_service.summary(db, user, plan_id)


@router.get("/plans/{plan_id}/change-logs", response_model=list[ChangeLogOut],
            summary="计划变更日志")
def change_logs(plan_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan_service.change_logs(db, user, plan_id)


@router.get("/me/tasks", response_model=list[TaskOut], summary="我的资料任务")
def my_tasks(status: str = "", project_id: str = "", overdue: bool = False,
             db: Session = Depends(get_db), user=Depends(get_current_user)):
    return plan_service.my_tasks(db, user, status=status, project_id=project_id, overdue=overdue)


@router.post("/plans/{plan_id}/items/{item_id}:create-document",
             response_model=PlanItemDocumentOut, status_code=201,
             summary="由计划项生成资料（一键编制）")
def create_document_from_item(plan_id: str, item_id: str, request: Request,
                              payload: Optional[PlanItemDocumentIn] = None,
                              db: Session = Depends(get_db),
                              user=Depends(get_current_user)):
    body = payload or PlanItemDocumentIn()
    return plan_service.create_document_from_item(
        db, user, request, plan_id, item_id,
        template_version_id=body.template_version_id, title=body.title,
    )
