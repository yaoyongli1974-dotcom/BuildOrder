"""套餐、订阅与权益校验：所有限制在后端执行，前端隐藏仅影响展示。"""
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.config import settings
from app.core.errors import err
from app.models.attachment import Attachment
from app.models.document import Document
from app.models.organization import OrganizationMember
from app.models.product import Plan, Subscription, SubscriptionEvent
from app.models.project import Project, ProjectMember
from app.models.user import Organization, User

SCOPE_USER = "user"
SCOPE_ORG = "org"

DEFAULT_FEATURES = {
    "max_projects": 3,
    "max_members": 3,
    "max_documents": 100,
    "max_storage_bytes": 200 * 1024 * 1024,
    "max_batch_generate": 20,
    "max_batch_export": 20,
    "quality_advanced": False,
    "ai_suggestions": False,
    "admin_features": False,
    "export_formats": ["pdf", "xlsx"],
    "template_scope": "public",
}

FEATURE_LABELS = {
    "max_projects": ("项目数量", "个"),
    "max_members": ("成员数量", "人"),
    "max_documents": ("资料数量", "份"),
    "max_storage_bytes": ("存储容量", "MB"),
    "max_batch_generate": ("单次批量生成", "份"),
    "max_batch_export": ("单次批量导出", "份"),
    "quality_advanced": ("高级质量检查", ""),
    "ai_suggestions": ("AI 辅助建议", ""),
    "admin_features": ("企业管理功能", ""),
}

DEFAULT_PLANS = [
    {
        "code": "free", "name": "免费体验版", "price_cents": 0, "trial_days": 0, "sort_order": 10,
        "description": "适合个人试用与小规模工程资料编制。",
        "features": {
            "max_projects": 20, "max_members": 10, "max_documents": 1000,
            "max_storage_bytes": 200 * 1024 * 1024, "max_batch_generate": 20,
            "max_batch_export": 20, "quality_advanced": False,
            "ai_suggestions": False, "admin_features": False,
            "export_formats": ["pdf", "xlsx"], "template_scope": "public",
        },
    },
    {
        "code": "pro", "name": "个人专业版", "price_cents": 9900, "trial_days": 14, "sort_order": 20,
        "description": "面向专业资料员，支持批量生成、批量导出与高级质检。",
        "features": {
            "max_projects": 50, "max_members": 10, "max_documents": 5000,
            "max_storage_bytes": 5 * 1024 * 1024 * 1024, "max_batch_generate": 200,
            "max_batch_export": 200, "quality_advanced": True,
            "ai_suggestions": True, "admin_features": False,
            "export_formats": ["pdf", "xlsx"], "template_scope": "all",
        },
    },
    {
        "code": "team", "name": "团队版", "price_cents": 29900, "trial_days": 14, "sort_order": 30,
        "description": "面向资料团队，支持多成员协作与较大批量任务。",
        "features": {
            "max_projects": 200, "max_members": 50, "max_documents": 50000,
            "max_storage_bytes": 50 * 1024 * 1024 * 1024, "max_batch_generate": 500,
            "max_batch_export": 500, "quality_advanced": True,
            "ai_suggestions": True, "admin_features": True,
            "export_formats": ["pdf", "xlsx"], "template_scope": "all",
        },
    },
    {
        "code": "enterprise", "name": "企业版", "price_cents": 99900, "trial_days": 30, "sort_order": 40,
        "description": "面向企业客户，可配置更高额度与专属支持。",
        "features": {
            "max_projects": None, "max_members": None, "max_documents": None,
            "max_storage_bytes": None, "max_batch_generate": 1000,
            "max_batch_export": 1000, "quality_advanced": True,
            "ai_suggestions": True, "admin_features": True,
            "export_formats": ["pdf", "xlsx"], "template_scope": "all",
        },
    },
]


def ensure_default_plans(db: Session) -> list[Plan]:
    plans = db.execute(select(Plan).order_by(Plan.sort_order)).scalars().all()
    if plans:
        return list(plans)
    for item in DEFAULT_PLANS:
        try:
            # 并发首次下单会同时播种套餐；每个套餐用 savepoint 吸收唯一键冲突。
            with db.begin_nested():
                db.add(Plan(**item, currency="CNY", billing_period="month", is_active=True))
                db.flush()
        except IntegrityError:
            continue
    db.commit()
    return list(db.execute(select(Plan).order_by(Plan.sort_order)).scalars().all())


def get_plan(db: Session, code: str, *, required: bool = True) -> Optional[Plan]:
    plan = db.execute(select(Plan).where(Plan.code == code, Plan.is_active.is_(True))).scalar_one_or_none()
    if plan is None and required:
        err(404, "PLAN_NOT_FOUND", "套餐不存在或已停用")
    return plan


def _owner_filter(sub: Subscription):
    return [sub.organization_id, sub.user_id]


def find_subscription(db: Session, organization_id: Optional[str] = None,
                      user_id: Optional[str] = None) -> Optional[Subscription]:
    if organization_id:
        return db.execute(select(Subscription).where(
            Subscription.organization_id == organization_id)).scalar_one_or_none()
    if user_id:
        return db.execute(select(Subscription).where(
            Subscription.user_id == user_id)).scalar_one_or_none()
    return None


def _record_event(db: Session, sub: Subscription, event: str, from_status: str,
                  actor_id: str = "", detail: dict | None = None) -> None:
    db.add(SubscriptionEvent(
        subscription_id=sub.id, event=event, from_status=from_status,
        to_status=sub.status, plan_code=sub.plan_code, actor_id=actor_id,
        detail=detail or {},
    ))


def _expire_trial(db: Session, sub: Subscription) -> bool:
    if sub.status == "trialing" and sub.trial_ends_at and sub.trial_ends_at <= utcnow():
        sub.status = "expired"
        _record_event(db, sub, "trial_expired", "trialing", detail={"trial_ends_at": str(sub.trial_ends_at)})
        db.commit()
        return True
    return False


def resolve_owner(db: Session, user, organization_id: Optional[str] = None,
                  project_id: Optional[str] = None) -> tuple[Optional[str], str, str]:
    """返回 (organization_id, user_id, scope)；项目优先跟随组织订阅。"""
    if project_id:
        project = db.get(Project, project_id)
        if project is not None:
            if project.organization_id:
                return project.organization_id, project.owner_id, SCOPE_ORG
            return None, project.owner_id, SCOPE_USER
    if organization_id:
        return organization_id, user.id, SCOPE_ORG
    return None, user.id, SCOPE_USER


def effective_plan(db: Session, organization_id: Optional[str] = None,
                   user_id: Optional[str] = None) -> tuple[Plan, Optional[Subscription], str]:
    ensure_default_plans(db)
    sub = find_subscription(db, organization_id, user_id)
    if sub:
        _expire_trial(db, sub)
        if sub.status in {"active", "trialing"}:
            plan = get_plan(db, sub.plan_code, required=False)
            if plan:
                return plan, sub, SCOPE_ORG if organization_id else SCOPE_USER
    return get_plan(db, "free"), sub, SCOPE_ORG if organization_id else SCOPE_USER


def usage_counts(db: Session, organization_id: Optional[str] = None,
                 user_id: Optional[str] = None) -> dict:
    if organization_id:
        projects = db.execute(select(func.count(Project.id)).where(
            Project.organization_id == organization_id)).scalar_one()
        documents = db.execute(select(func.count(Document.id)).join(
            Project, Project.id == Document.project_id).where(
            Project.organization_id == organization_id)).scalar_one()
        members = db.execute(select(func.count(OrganizationMember.id)).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.status == "active")).scalar_one()
        storage = db.execute(select(func.coalesce(func.sum(Attachment.size), 0)).join(
            Project, Project.id == Attachment.project_id).where(
            Project.organization_id == organization_id)).scalar_one()
    else:
        projects = db.execute(select(func.count(Project.id)).where(
            Project.owner_id == user_id)).scalar_one()
        documents = db.execute(select(func.count(Document.id)).join(
            Project, Project.id == Document.project_id).where(
            Project.owner_id == user_id)).scalar_one()
        members = db.execute(select(func.count(ProjectMember.id)).join(
            Project, Project.id == ProjectMember.project_id).where(
            Project.owner_id == user_id)).scalar_one()
        storage = db.execute(select(func.coalesce(func.sum(Attachment.size), 0)).join(
            Project, Project.id == Attachment.project_id).where(
            Project.owner_id == user_id)).scalar_one()
    return {
        "projects": int(projects or 0), "documents": int(documents or 0),
        "members": int(members or 0), "storage_bytes": int(storage or 0),
    }


def entitlements_snapshot(db: Session, user, organization_id: Optional[str] = None,
                          project_id: Optional[str] = None) -> dict:
    org_id, owner_id, scope = resolve_owner(db, user, organization_id, project_id)
    plan, sub, _ = effective_plan(db, org_id, owner_id)
    usage = usage_counts(db, org_id, owner_id)
    features = {**DEFAULT_FEATURES, **(plan.features or {})}
    items = []
    for key, (label, unit) in FEATURE_LABELS.items():
        value = features.get(key, DEFAULT_FEATURES.get(key))
        if key in {"quality_advanced", "ai_suggestions", "admin_features"}:
            items.append({"key": key, "label": label, "enabled": bool(value),
                          "limit": None, "used": None, "unit": unit})
            continue
        used = None
        if key == "max_projects":
            used = usage["projects"]
        elif key == "max_documents":
            used = usage["documents"]
        elif key == "max_members":
            used = usage["members"]
        elif key == "max_storage_bytes":
            used = usage["storage_bytes"]
        if key == "max_storage_bytes":
            limit = value
            used = None if used is None else int(used / (1024 * 1024))
            limit = None if limit is None else int(limit / (1024 * 1024))
        else:
            limit = value
        items.append({"key": key, "label": label, "enabled": limit is None or (used or 0) < limit
                      if key.startswith("max_") else bool(value),
                      "limit": limit, "used": used, "unit": unit})
    return {
        "plan_code": plan.code, "plan_name": plan.name,
        "status": sub.status if sub else "free", "trial_ends_at": sub.trial_ends_at if sub else None,
        "scope": scope, "items": items, "features": features,
        "usage": usage, "organization_id": org_id,
    }


def check_feature(db: Session, user, key: str, *, amount: int = 1,
                  organization_id: Optional[str] = None, project_id: Optional[str] = None) -> dict:
    snapshot = entitlements_snapshot(db, user, organization_id, project_id)
    features = snapshot["features"]
    value = features.get(key, DEFAULT_FEATURES.get(key))
    if key in {"quality_advanced", "ai_suggestions", "admin_features"}:
        if not value:
            err(402, "PLAN_FEATURE_REQUIRED", "当前套餐不包含该功能，请升级套餐", {
                "feature": key, "plan_code": snapshot["plan_code"]})
        return snapshot
    if value is None:
        return snapshot
    usage = snapshot["usage"]
    used_key = {"max_projects": "projects", "max_documents": "documents",
                "max_members": "members", "max_storage_bytes": "storage_bytes"}.get(key)
    if used_key:
        used = usage.get(used_key, 0)
        if key == "max_storage_bytes":
            if used + amount > value:
                err(402, "PLAN_LIMIT_EXCEEDED", "存储容量已超出当前套餐上限，请升级套餐", {
                    "feature": key, "limit": value, "used": used,
                    "plan_code": snapshot["plan_code"]})
        elif used + amount > value:
            err(402, "PLAN_LIMIT_EXCEEDED", "已超出当前套餐额度，请升级套餐", {
                "feature": key, "limit": value, "used": used,
                "plan_code": snapshot["plan_code"]})
    elif amount > value:
        err(402, "PLAN_LIMIT_EXCEEDED", "单次操作数量超出套餐上限，请减少数量或升级套餐", {
            "feature": key, "limit": value, "amount": amount,
            "plan_code": snapshot["plan_code"]})
    return snapshot


def _check_owner_permission(db: Session, user, organization_id: Optional[str]) -> None:
    if organization_id:
        from app.services.organization_service import check_org_access
        check_org_access(db, user, organization_id, "admin")


def subscribe(db: Session, user, plan_code: str, organization_id: Optional[str] = None,
              request=None, trial: bool = False) -> Subscription:
    plan = get_plan(db, plan_code)
    # 生产环境付费套餐只能由已验签支付回调开通；直接订阅接口不得成为免费升级后门。
    # 试用仍允许，但必须有明确试用期，不能借 trial 永久占用付费权益。
    if (settings.ENVIRONMENT == "production" and not trial
            and int(plan.price_cents or 0) > 0):
        err(409, "PAYMENT_REQUIRED",
            "生产环境付费套餐必须通过已完成支付的订单开通，直接订阅已禁用")
    _check_owner_permission(db, user, organization_id)
    sub = find_subscription(db, organization_id, user.id if not organization_id else None)
    now = utcnow()
    if trial:
        if sub:
            if sub.status == "active" and sub.plan_code == plan_code:
                err(409, "SUBSCRIPTION_ACTIVE", "已处于该套餐订阅状态")
            used = db.execute(select(func.count(SubscriptionEvent.id)).where(
                SubscriptionEvent.subscription_id == sub.id,
                SubscriptionEvent.event == "trial_started")).scalar_one()
            if used:
                err(409, "TRIAL_ALREADY_USED", "该账号已使用过试用期")
        if plan.trial_days <= 0:
            err(422, "PLAN_NO_TRIAL", "该套餐不提供试用")
    if sub is None:
        sub = Subscription(
            organization_id=organization_id,
            user_id=None if organization_id else user.id,
            plan_code=plan_code, created_by=user.id,
        )
        db.add(sub)
        db.flush()
        old_status = ""
    else:
        old_status = sub.status
        sub.plan_code = plan_code
    if trial:
        sub.status = "trialing"
        sub.trial_ends_at = now + timedelta(days=plan.trial_days)
        sub.period_start = now
        sub.period_end = sub.trial_ends_at
        event = "trial_started"
    else:
        sub.status = "active"
        sub.trial_ends_at = None
        sub.period_start = now
        sub.period_end = now + timedelta(days=30)
        event = "subscription_changed" if old_status else "subscription_created"
    sub.cancel_at_period_end = False
    db.add(sub)
    _record_event(db, sub, event, old_status, actor_id=user.id,
                  detail={"plan_code": plan.code, "organization_id": organization_id})
    if request is not None:
        record_audit(db, request, "billing." + event, "subscription", sub.id,
                     organization_id, {"plan_code": plan.code, "status": sub.status})
    db.commit()
    db.refresh(sub)
    return sub


def cancel(db: Session, user, organization_id: Optional[str] = None, request=None) -> Subscription:
    _check_owner_permission(db, user, organization_id)
    sub = find_subscription(db, organization_id, user.id if not organization_id else None)
    if not sub or sub.status not in {"active", "trialing"}:
        err(404, "SUBSCRIPTION_NOT_FOUND", "当前没有可取消的订阅")
    old = sub.status
    sub.status = "canceled"
    sub.cancel_at_period_end = True
    sub.period_end = utcnow()
    db.add(sub)
    _record_event(db, sub, "subscription_canceled", old, actor_id=user.id)
    if request is not None:
        record_audit(db, request, "billing.subscription_cancel", "subscription", sub.id,
                     organization_id, {"plan_code": sub.plan_code})
    db.commit()
    db.refresh(sub)
    return sub


def update_plan(db: Session, user, code: str, data: dict, request=None) -> Plan:
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可配置套餐")
    plan = db.execute(select(Plan).where(Plan.code == code)).scalar_one_or_none()
    if not plan:
        err(404, "PLAN_NOT_FOUND", "套餐不存在")
    for key, value in data.items():
        if key in {"code"}:
            continue
        if hasattr(plan, key):
            setattr(plan, key, value)
    db.add(plan)
    if request is not None:
        record_audit(db, request, "billing.plan_update", "plan", plan.id, None,
                     {"code": plan.code, "changed": list(data.keys())})
    db.commit()
    db.refresh(plan)
    return plan
