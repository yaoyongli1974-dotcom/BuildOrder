from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import err
from app.models.product import Plan, SubscriptionEvent
from app.schemas.product import (
    EntitlementsOut, PlanIn, PlanOut, SubscribeIn, SubscriptionOut, UsageOut,
)
from app.services import billing_service
from app.services.organization_service import check_org_access

router = APIRouter(prefix="/billing", tags=["商业套餐与权益"])


def _check_read(db: Session, user, organization_id: Optional[str]) -> None:
    if organization_id:
        check_org_access(db, user, organization_id, "viewer")


def _current_sub(db: Session, user, organization_id: Optional[str]):
    return billing_service.find_subscription(
        db, organization_id, None if organization_id else user.id)


@router.get("/plans", response_model=list[PlanOut], summary="套餐列表")
def list_plans(db: Session = Depends(get_db), user=Depends(get_current_user)):
    billing_service.ensure_default_plans(db)
    rows = db.execute(select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.sort_order)).scalars().all()
    return [PlanOut.model_validate(r) for r in rows]


@router.post("/plans", response_model=PlanOut, status_code=201, summary="创建套餐（系统管理员）")
def create_plan(payload: PlanIn, request: Request, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可配置套餐")
    if db.execute(select(Plan).where(Plan.code == payload.code)).scalar_one_or_none():
        err(409, "PLAN_EXISTS", "套餐编码已存在")
    row = Plan(**payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return PlanOut.model_validate(row)


@router.patch("/plans/{code}", response_model=PlanOut, summary="修改套餐配置（系统管理员）")
def update_plan(code: str, payload: PlanIn, request: Request, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    row = billing_service.update_plan(db, user, code, payload.model_dump(exclude={"code"}),
                                      request=request)
    return PlanOut.model_validate(row)


@router.get("/subscription", summary="当前订阅状态")
def subscription_status(organization_id: Optional[str] = None, db: Session = Depends(get_db),
                        user=Depends(get_current_user)):
    _check_read(db, user, organization_id)
    sub = _current_sub(db, user, organization_id)
    if sub:
        billing_service._expire_trial(db, sub)
        return {"subscription": SubscriptionOut.model_validate(sub),
                "plan_code": sub.plan_code, "status": sub.status,
                "trial_ends_at": sub.trial_ends_at}
    return {"subscription": None, "plan_code": "free", "status": "free", "trial_ends_at": None}


@router.post("/subscribe", response_model=SubscriptionOut, summary="变更套餐（不改真实支付）")
def subscribe(payload: SubscribeIn, request: Request, db: Session = Depends(get_db),
              user=Depends(get_current_user)):
    return SubscriptionOut.model_validate(billing_service.subscribe(
        db, user, payload.plan_code, payload.organization_id, request=request))


@router.post("/trial", response_model=SubscriptionOut, summary="开始套餐试用")
def start_trial(payload: SubscribeIn, request: Request, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    return SubscriptionOut.model_validate(billing_service.subscribe(
        db, user, payload.plan_code, payload.organization_id, request=request, trial=True))


@router.post("/cancel", response_model=SubscriptionOut, summary="取消订阅（保留数据）")
def cancel_subscription(request: Request, organization_id: Optional[str] = None,
                        db: Session = Depends(get_db), user=Depends(get_current_user)):
    return SubscriptionOut.model_validate(billing_service.cancel(
        db, user, organization_id, request=request))


@router.get("/entitlements", response_model=EntitlementsOut, summary="当前生效权益与用量")
def entitlements(organization_id: Optional[str] = None, project_id: Optional[str] = None,
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    _check_read(db, user, organization_id)
    if project_id:
        from app.services.permission import check_project_access
        check_project_access(db, user, project_id, "viewer")
    data = billing_service.entitlements_snapshot(db, user, organization_id, project_id)
    return EntitlementsOut(**{k: data[k] for k in (
        "plan_code", "plan_name", "status", "trial_ends_at", "scope", "items", "features")})


@router.get("/usage", response_model=UsageOut, summary="当前套餐用量")
def usage(organization_id: Optional[str] = None, db: Session = Depends(get_db),
          user=Depends(get_current_user)):
    _check_read(db, user, organization_id)
    data = billing_service.entitlements_snapshot(db, user, organization_id)
    return UsageOut(scope=data["scope"], organization_id=organization_id,
                    plan_code=data["plan_code"], status=data["status"],
                    metrics=data["usage"])


@router.get("/events", summary="订阅变更记录")
def subscription_events(organization_id: Optional[str] = None,
                        limit: int = Query(50, ge=1, le=200),
                        db: Session = Depends(get_db), user=Depends(get_current_user)):
    _check_read(db, user, organization_id)
    sub = _current_sub(db, user, organization_id)
    if not sub:
        return []
    rows = db.execute(select(SubscriptionEvent).where(
        SubscriptionEvent.subscription_id == sub.id).order_by(
        SubscriptionEvent.created_at.desc()).limit(limit)).scalars().all()
    return [{"id": e.id, "event": e.event, "from_status": e.from_status,
             "to_status": e.to_status, "plan_code": e.plan_code,
             "detail": e.detail, "created_at": e.created_at} for e in rows]
