"""Onboarding 状态与运营统计（全部基于真实数据）。"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import err
from app.models.audit import AuditLog
from app.models.document import Document
from app.models.export import ExportJob
from app.models.product import (
    AiSuggestion, ExportBatch, GenerationJob, OnboardingState, ProjectCatalog,
    QualityRun, Subscription, SubscriptionEvent,
)
from app.models.project import Project, ProjectMember
from app.models.review import TemplateReview
from app.models.user import User
from app.services.organization_service import check_org_access

STEPS = [
    ("create_project", "创建第一个工程"),
    ("complete_profile", "填写工程基本信息"),
    ("choose_catalog", "选择工程资料目录"),
    ("create_document", "创建第一份资料"),
    ("try_review", "体验模板审核"),
    ("try_export", "体验资料导出"),
]


def _derive(db: Session, user) -> dict:
    project = db.execute(select(Project).where(
        Project.owner_id == user.id).order_by(Project.created_at).limit(1)).scalar_one_or_none()
    if project is None:
        project = db.execute(select(Project).join(
            ProjectMember, ProjectMember.project_id == Project.id).where(
            ProjectMember.user_id == user.id).order_by(Project.created_at).limit(1)).scalar_one_or_none()
    facts = {"create_project": project is not None}
    if project:
        basic = project.basic_info or {}
        facts["complete_profile"] = bool(basic or project.address or project.build_unit)
        facts["choose_catalog"] = bool(db.execute(select(ProjectCatalog.id).where(
            ProjectCatalog.project_id == project.id)).first())
        facts["create_document"] = bool(db.execute(select(Document.id).where(
            Document.project_id == project.id).limit(1)).first())
        facts["try_review"] = bool(db.execute(select(TemplateReview.id).where(
            TemplateReview.template_id.in_(select(Document.template_id).where(
                Document.project_id == project.id)),
            TemplateReview.state.in_(["submitted", "reviewing", "approved"])).limit(1)).first())
        facts["try_export"] = bool(db.execute(select(ExportJob.id).where(
            ExportJob.project_id == project.id).limit(1)).first())
    else:
        facts.update({k: False for k, _ in STEPS if k != "create_project"})
    return facts


def get_onboarding(db: Session, user, organization_id: str | None = None) -> dict:
    # 组织 ID 来自查询参数，不能未经归属校验直接写入 onboarding_states。
    if organization_id:
        check_org_access(db, user, organization_id)
    state = db.execute(select(OnboardingState).where(
        OnboardingState.user_id == user.id)).scalar_one_or_none()
    stored = dict(state.steps or {}) if state else {}
    facts = _derive(db, user)
    steps = []
    for key, label in STEPS:
        entry = stored.get(key) or {}
        completed = bool(entry.get("completed") or facts.get(key))
        steps.append({"key": key, "label": label, "completed": completed,
                      "completed_at": entry.get("completed_at")})
    current = next((s["key"] for s in steps if not s["completed"]), "done")
    completed_all = all(s["completed"] for s in steps)
    if state is None:
        state = OnboardingState(user_id=user.id, organization_id=organization_id,
                                steps=stored, current_step=current)
        db.add(state)
    else:
        state.steps = stored
        state.current_step = current
        state.organization_id = organization_id or state.organization_id
        db.add(state)
    if completed_all and state.completed_at is None:
        state.completed_at = utcnow()
    db.commit()
    total = len(steps)
    done = len([s for s in steps if s["completed"]])
    return {"steps": steps, "current_step": current, "completed": completed_all,
            "completion_rate": round(done * 100 / total, 1)}


def mark_step(db: Session, user, step: str, completed: bool = True,
              organization_id: str | None = None) -> dict:
    if step not in {k for k, _ in STEPS}:
        err(422, "INVALID_ONBOARDING_STEP", "未知的 onboarding 步骤")
    if organization_id:
        check_org_access(db, user, organization_id)
    state = db.execute(select(OnboardingState).where(
        OnboardingState.user_id == user.id)).scalar_one_or_none()
    if state is None:
        state = OnboardingState(user_id=user.id, organization_id=organization_id, steps={})
        db.add(state)
        db.flush()
    steps = dict(state.steps or {})
    steps[step] = {"completed": completed,
                   "completed_at": str(utcnow()) if completed else None}
    state.steps = steps
    db.add(state)
    db.commit()
    return get_onboarding(db, user, organization_id)


def analytics(db: Session, user) -> dict:
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可查看运营统计")
    now = utcnow()
    since = now - timedelta(days=30)
    users_total = db.execute(select(func.count(User.id))).scalar_one()
    users_new = db.execute(select(func.count(User.id)).where(User.created_at >= since)).scalar_one()
    users_active = db.execute(select(func.count(User.id)).where(
        User.last_login_at >= since)).scalar_one()
    projects = dict(db.execute(select(Project.status, func.count(Project.id)).group_by(
        Project.status)).all())
    doc_status = dict(db.execute(select(Document.status, func.count(Document.id)).group_by(
        Document.status)).all())
    docs_new = db.execute(select(func.count(Document.id)).where(
        Document.created_at >= since)).scalar_one()
    exports = db.execute(select(func.count(ExportJob.id))).scalar_one()
    exports_new = db.execute(select(func.count(ExportJob.id)).where(
        ExportJob.created_at >= since)).scalar_one()
    batch_exports = db.execute(select(func.count(ExportBatch.id))).scalar_one()
    generation_jobs = db.execute(select(func.count(GenerationJob.id))).scalar_one()
    quality_runs = db.execute(select(func.count(QualityRun.id))).scalar_one()
    ai_suggestions = db.execute(select(func.count(AiSuggestion.id))).scalar_one()
    subs = db.execute(select(Subscription)).scalars().all()
    plan_counts: dict[str, int] = {}
    for s in subs:
        if s.status in {"active", "trialing"}:
            plan_counts[s.plan_code] = plan_counts.get(s.plan_code, 0) + 1
    trials = db.execute(select(func.count(SubscriptionEvent.id)).where(
        SubscriptionEvent.event == "trial_started")).scalar_one()
    conversions = db.execute(select(func.count(SubscriptionEvent.id)).where(
        SubscriptionEvent.event == "subscription_changed",
        SubscriptionEvent.from_status == "trialing")).scalar_one()
    audit_actions = dict(db.execute(select(AuditLog.action, func.count(AuditLog.id)).where(
        AuditLog.created_at >= since).group_by(AuditLog.action).order_by(
        func.count(AuditLog.id).desc()).limit(10)).all())
    daily_rows = db.execute(select(Document.created_at).where(
        Document.created_at >= since)).scalars().all()
    daily: dict[str, int] = {}
    for ts in daily_rows:
        key = ts.strftime("%Y-%m-%d")
        daily[key] = daily.get(key, 0) + 1
    daily_series = [{"date": (since + timedelta(days=i)).strftime("%Y-%m-%d"),
                     "documents": daily.get((since + timedelta(days=i)).strftime("%Y-%m-%d"), 0)}
                    for i in range(31)]
    return {
        "generated_at": now,
        "users": {"total": users_total, "new_30d": users_new, "active_30d": users_active},
        "projects": {"total": sum(projects.values()), "by_status": projects},
        "documents": {"total": sum(doc_status.values()), "by_status": doc_status,
                      "new_30d": docs_new},
        "exports": {"single_total": exports, "single_30d": exports_new,
                    "batch_total": batch_exports},
        "features": {"generation_jobs": generation_jobs, "quality_runs": quality_runs,
                     "ai_suggestions": ai_suggestions},
        "plans": {"active_by_plan": plan_counts, "trials_started": trials,
                  "trial_conversions": conversions,
                  "conversion_rate": round(conversions * 100 / trials, 1) if trials else 0.0},
        "audit_top_actions_30d": audit_actions,
        "documents_daily_30d": daily_series,
        "definitions": {
            "active_30d": "最近 30 天有登录记录的用户数",
            "trial_conversions": "由 trialing 转为付费订阅的事件数（不含真实支付，仅状态变化）",
            "documents_new_30d": "最近 30 天创建的 Document 行数",
        },
    }
