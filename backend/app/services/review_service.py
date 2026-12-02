"""模板审核会签：服务端状态机、内容冻结、并发保护与审计。"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.review import (
    ACTIVE_REVIEW_STATES, ReviewComment, ReviewStep, TemplateReview,
)
from app.models.template import Template, TemplateVersion
from app.models.user import User
from app.services.formula_graph import canonical_json


def content_hash(ver: TemplateVersion) -> str:
    """审核内容指纹。

    仅覆盖作者可编辑、会影响成品的模板内容。`metadata_snapshot` 是发布时由
    模板元数据生成的运行时快照（`_publish_in_session` 会写入），不属于版本
    内容，若纳入哈希会导致“审批时的哈希”与“发布后的哈希”永久不一致。
    """
    payload = {
        "template_id": ver.template_id,
        "version": ver.version,
        "schema_version": ver.schema_version,
        "field_schema": ver.field_schema or {},
        "table_layout": ver.table_layout or {},
        "validation_rules": ver.validation_rules or {},
        "print_config": ver.print_config or {},
        "formulas": ver.formulas or {},
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


# 审核状态机白名单：只允许从进行中状态迁移到确定终态，或 submitted → reviewing。
ALLOWED_REVIEW_TRANSITIONS = {
    "submitted": {"reviewing", "approved", "returned", "rejected", "withdrawn", "cancelled"},
    "reviewing": {"approved", "returned", "rejected", "withdrawn", "cancelled"},
}


def _transition(review: TemplateReview, target: str) -> None:
    allowed = ALLOWED_REVIEW_TRANSITIONS.get(review.state, set())
    if target not in allowed:
        err(409, "INVALID_REVIEW_TRANSITION",
            f"不允许的审核状态转换：{review.state} → {target}")
    review.state = target


def _commit(db: Session) -> None:
    """提交并把并发写冲突转换为可重试的 409，避免 SQLite/PG 下的 500。"""
    try:
        db.commit()
    except (StaleDataError, IntegrityError, OperationalError):
        db.rollback()
        err(409, "REVIEW_CONFLICT", "审核状态已被其他操作更新，请刷新后重试")


def _now() -> datetime:
    return utcnow()


def _review_out(review: TemplateReview, steps: list[ReviewStep] | None = None,
                comments: list[ReviewComment] | None = None) -> dict:
    return {
        "id": review.id, "template_id": review.template_id,
        "template_version_id": review.template_version_id,
        "content_hash": review.content_hash, "state": review.state,
        "mode": review.mode, "required_approvals": review.required_approvals,
        "version_no": review.version_no, "flow_version": review.flow_version,
        "submitted_by": review.submitted_by, "submitted_at": review.submitted_at,
        "due_at": review.due_at, "decided_at": review.decided_at,
        "decision_reason": review.decision_reason,
        "metadata_snapshot": review.metadata_snapshot or {},
        "steps": [{
            "id": s.id, "reviewer_id": s.reviewer_id, "order_index": s.order_index,
            "status": s.status, "decided_at": s.decided_at, "comment": s.comment,
        } for s in (steps or [])],
        "comments": [{
            "id": c.id, "author_id": c.author_id, "action": c.action,
            "comment": c.comment, "created_at": c.created_at,
        } for c in (comments or [])],
    }


def _steps(db: Session, review_id: str) -> list[ReviewStep]:
    return list(db.execute(
        select(ReviewStep).where(ReviewStep.review_id == review_id)
        .order_by(ReviewStep.order_index, ReviewStep.created_at)).scalars())


def _comments(db: Session, review_id: str) -> list[ReviewComment]:
    return list(db.execute(
        select(ReviewComment).where(ReviewComment.review_id == review_id)
        .order_by(ReviewComment.created_at)).scalars())


def _add_comment(db: Session, review_id: str, author_id: str, action: str,
                 comment: str, step_id: str | None = None) -> None:
    db.add(ReviewComment(review_id=review_id, step_id=step_id, author_id=author_id,
                         action=action, comment=comment[:4000]))


def can_manage_template(tpl: Template, user) -> bool:
    return user.role == "system_admin" or tpl.created_by == user.id


def can_view_review(db: Session, user, review: TemplateReview) -> bool:
    if user.role == "system_admin":
        return True
    if review.submitted_by == user.id:
        return True
    return bool(db.execute(select(ReviewStep.id).where(
        ReviewStep.review_id == review.id, ReviewStep.reviewer_id == user.id)).first())


def invalidate_active_reviews(db: Session, template_id: str, reason: str,
                              actor_id: str | None = None) -> int:
    """模板内容/版本变化时使进行中的审核失效（保留历史记录）。

    只允许取消仍处于 submitted/reviewing 的审核；已批准（含已发布）的终态
    记录是审计历史，不能被普通业务操作改写。
    """
    reviews = db.execute(
        select(TemplateReview).where(
            TemplateReview.template_id == template_id,
            TemplateReview.state.in_(ACTIVE_REVIEW_STATES),
        ).with_for_update()
    ).scalars().all()
    for review in reviews:
        _transition(review, "cancelled")
        review.decision_reason = reason
        review.decided_at = _now()
        _add_comment(db, review.id, actor_id or review.submitted_by, "invalidate", reason)
        db.add(review)
    tpl = db.get(Template, template_id)
    if tpl and tpl.review_state in ACTIVE_REVIEW_STATES:
        tpl.review_state = "none"
        tpl.review_version_id = None
        tpl.approved_review_id = None
        tpl.approved_content_hash = ""
        db.add(tpl)
    return len(reviews)


def submit_review(db: Session, user, tpl: Template, version_id: str,
                  reviewer_ids: list[str], mode: str = "parallel",
                  required_approvals: int = 1, due_hours: int | None = None,
                  request=None) -> dict:
    if not can_manage_template(tpl, user):
        err(403, "TEMPLATE_FORBIDDEN", "仅模板作者或系统管理员可提交审核")
    if tpl.status in {"disabled", "deprecated"}:
        err(409, "TEMPLATE_NOT_AVAILABLE", "停用或废止模板不能提交审核")
    ver = db.get(TemplateVersion, version_id)
    if not ver or ver.template_id != tpl.id:
        err(404, "VERSION_NOT_FOUND", "模板版本不存在")
    if ver.status in {"published", "active"}:
        err(409, "VERSION_ALREADY_PUBLISHED", "已发布版本无需再次审核")
    if ver.version != tpl.current_version:
        err(409, "VERSION_NOT_LATEST", "只能提交当前最新版本进行审核")
    active = db.execute(select(TemplateReview).where(
        TemplateReview.template_id == tpl.id,
        TemplateReview.state.in_(ACTIVE_REVIEW_STATES))).scalars().first()
    if active:
        err(409, "REVIEW_ALREADY_ACTIVE", "该模板已有进行中的审核")
    if mode not in {"single", "parallel", "sequential"}:
        err(422, "INVALID_REVIEW_MODE", "审核模式只能为 single/parallel/sequential")
    unique_reviewers = list(dict.fromkeys(reviewer_ids or []))
    if not unique_reviewers:
        err(422, "REVIEWERS_REQUIRED", "至少指定一名审核人")
    if mode == "single" and len(unique_reviewers) != 1:
        err(422, "SINGLE_REVIEWER_REQUIRED", "单人审核只能指定一名审核人")
    users = db.execute(select(User).where(User.id.in_(unique_reviewers))).scalars().all()
    if len(users) != len(unique_reviewers) or any(not u.is_active for u in users):
        err(422, "INVALID_REVIEWER", "审核人不存在或已停用")
    if mode == "sequential":
        required_approvals = len(unique_reviewers)
    if not 1 <= required_approvals <= len(unique_reviewers):
        err(422, "INVALID_REQUIRED_APPROVALS", "必要审批人数必须在 1 到审核人数之间")
    if any(uid == tpl.created_by for uid in unique_reviewers) and user.role != "system_admin":
        err(422, "SELF_REVIEW_FORBIDDEN", "模板作者不能被指定为自己的普通审核人")

    version_no = (db.execute(select(func.max(TemplateReview.version_no)).where(
        TemplateReview.template_id == tpl.id)).scalar_one() or 0) + 1
    review = TemplateReview(
        template_id=tpl.id, template_version_id=ver.id,
        content_hash=content_hash(ver), state="submitted", mode=mode,
        required_approvals=required_approvals, version_no=version_no,
        submitted_by=user.id, submitted_at=_now(),
        due_at=(_now() + timedelta(hours=due_hours)) if due_hours else None,
        metadata_snapshot={"template_code": tpl.template_code,
                           "template_name": tpl.template_name,
                           "version": ver.version},
    )
    db.add(review)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        err(409, "REVIEW_CONFLICT", "审核流程已存在，请刷新后重试")
    for index, reviewer_id in enumerate(unique_reviewers):
        db.add(ReviewStep(review_id=review.id, reviewer_id=reviewer_id,
                          order_index=index, status="pending"))
    _add_comment(db, review.id, user.id, "submit", f"提交审核，模式 {mode}")
    tpl.review_state = "submitted"
    tpl.review_version_id = ver.id
    tpl.approved_review_id = None
    tpl.approved_content_hash = ""
    if tpl.status in {"draft", "review"}:
        tpl.status = "review"
    tpl.status_changed_at = _now()
    tpl.status_changed_by = user.id
    db.add(tpl)
    record_audit(db, request, "template.review_submit", "template_review", review.id,
                 summary={"template_id": tpl.id, "version_id": ver.id,
                          "mode": mode, "reviewers": unique_reviewers,
                          "required_approvals": required_approvals})
    _commit(db)
    db.refresh(review)
    return _review_out(review, _steps(db, review.id), _comments(db, review.id))


def _load_review(db: Session, review_id: str) -> TemplateReview:
    review = db.execute(select(TemplateReview).where(TemplateReview.id == review_id)
                        .with_for_update().execution_options(populate_existing=True)).scalar_one_or_none()
    if not review:
        err(404, "REVIEW_NOT_FOUND", "审核流程不存在")
    return review


def expire_overdue(db: Session, request=None, actor_id: str = "system") -> int:
    """将到期的进行中审核退回。

    锁序与 decide/create_version 保持一致（template → review），候选按
    template_id 排序以避免两个巡检事务交叉加锁；加锁后重新校验状态与到期
    时间，避免覆盖并发完成的审批。
    """
    now = _now()
    candidates = db.execute(select(TemplateReview).where(
        TemplateReview.state.in_(ACTIVE_REVIEW_STATES),
        TemplateReview.due_at.is_not(None),
        TemplateReview.due_at < now,
    ).order_by(TemplateReview.template_id, TemplateReview.id)).scalars().all()
    expired = 0
    for stub in candidates:
        tpl = db.execute(
            select(Template).where(Template.id == stub.template_id)
            .with_for_update().execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if not tpl:
            continue
        review = db.execute(
            select(TemplateReview).where(TemplateReview.id == stub.id)
            .with_for_update().execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if (not review or review.state not in ACTIVE_REVIEW_STATES
                or not review.due_at or review.due_at >= now):
            continue
        _transition(review, "returned")
        review.decision_reason = "审核超时"
        review.decided_at = now
        _add_comment(db, review.id, actor_id, "timeout", "审核超时，自动退回")
        tpl.review_state = "returned"
        if tpl.status == "review":
            tpl.status = "draft"
        tpl.status_changed_at = now
        tpl.status_changed_by = actor_id
        db.add(tpl)
        db.add(review)
        record_audit(db, request, "template.review_timeout", "template_review", review.id,
                     summary={"template_id": review.template_id})
        expired += 1
    if expired:
        _commit(db)
    return expired


def decide_review(db: Session, user, review_id: str, action: str, comment: str,
                  force: bool = False, request=None) -> dict:
    if action not in {"approve", "return", "reject"}:
        err(422, "INVALID_REVIEW_ACTION", "审核动作只能为 approve/return/reject")
    stub = db.get(TemplateReview, review_id)
    if not stub:
        err(404, "REVIEW_NOT_FOUND", "审核流程不存在")
    # 统一锁序：先 template 后 review，与 create_version / expire_overdue 一致。
    tpl = db.execute(
        select(Template).where(Template.id == stub.template_id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if not tpl:
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    review = _load_review(db, review_id)
    if review.state not in ACTIVE_REVIEW_STATES:
        err(409, "REVIEW_NOT_ACTIVE", "审核流程已结束，不能重复操作")
    now = _now()
    if review.due_at and review.due_at < now:
        # 只处理当前审核，且已持有 template/review 行锁，避免全局巡检覆盖他人审批。
        _transition(review, "returned")
        review.decision_reason = "审核超时"
        review.decided_at = now
        _add_comment(db, review.id, "system", "timeout", "审核超时，自动退回")
        tpl.review_state = "returned"
        if tpl.status == "review":
            tpl.status = "draft"
        tpl.status_changed_at = now
        tpl.status_changed_by = "system"
        db.add(review); db.add(tpl)
        record_audit(db, request, "template.review_timeout", "template_review", review.id,
                     summary={"template_id": review.template_id})
        _commit(db)
        err(409, "REVIEW_EXPIRED", "审核已超时并被退回")

    ver = db.get(TemplateVersion, review.template_version_id)
    if not ver:
        err(409, "REVIEW_VERSION_MISSING", "审核绑定的模板版本不存在")

    # 先完成身份/步骤/顺序鉴权，再执行任何会改写审核状态的失效逻辑。
    step = db.execute(select(ReviewStep).where(
        ReviewStep.review_id == review.id, ReviewStep.reviewer_id == user.id)
        .with_for_update()).scalar_one_or_none()
    if not step:
        err(403, "NOT_A_REVIEWER", "当前用户不是该审核流程的审核人")
    if step.status != "pending":
        err(409, "REVIEW_STEP_DECIDED", "该审核步骤已处理，不能重复提交")

    if review.mode == "sequential":
        pending = db.execute(select(ReviewStep).where(
            ReviewStep.review_id == review.id, ReviewStep.status == "pending")
            .order_by(ReviewStep.order_index)).scalars().all()
        if pending and pending[0].id != step.id:
            err(409, "REVIEW_ORDER_VIOLATION", "顺序审批尚未轮到当前审核人")

    if action == "approve" and review.submitted_by == user.id:
        if not force:
            err(403, "SELF_APPROVAL_FORBIDDEN", "模板作者不得以普通权限批准自己提交的模板")
        if user.role != "system_admin":
            err(403, "ADMIN_REQUIRED", "仅系统管理员可强制自审")
        comment = (comment + "\n[管理员强制自审授权]").strip()

    if review.content_hash != content_hash(ver):
        _transition(review, "cancelled")
        review.decision_reason = "模板内容已变化，审批自动失效"
        review.decided_at = now
        if tpl.review_version_id == review.template_version_id:
            tpl.review_state = "none"
            tpl.review_version_id = None
            tpl.approved_review_id = None
            tpl.approved_content_hash = ""
        _add_comment(db, review.id, user.id, "invalidate", review.decision_reason)
        db.add(review); db.add(tpl)
        record_audit(db, request, "template.review_invalidated", "template_review", review.id,
                     summary={"reason": "content_hash_changed"})
        _commit(db)
        err(409, "REVIEW_CONTENT_CHANGED", "模板内容已变化，原审批自动失效，请重新提交")

    step.status = {"approve": "approved", "return": "returned", "reject": "rejected"}[action]
    step.decided_at = now
    step.comment = comment[:4000]
    db.add(step)
    try:
        db.flush()
    except (StaleDataError, IntegrityError, OperationalError):
        db.rollback()
        err(409, "REVIEW_CONFLICT", "审核状态已被其他操作更新，请刷新后重试")
    _add_comment(db, review.id, user.id, action, comment, step.id)

    if action in {"return", "reject"}:
        _transition(review, "returned" if action == "return" else "rejected")
        review.decision_reason = comment[:1000]
        review.decided_at = now
        tpl.review_state = review.state
        if tpl.status == "review":
            tpl.status = "draft"
    else:
        approved = db.execute(select(func.count(ReviewStep.id)).where(
            ReviewStep.review_id == review.id, ReviewStep.status == "approved")).scalar_one()
        if approved >= review.required_approvals:
            _transition(review, "approved")
            review.decided_at = now
            # 并行会签达标后，其余未处理的步骤标记 skipped，避免永久 pending。
            for rest in db.execute(select(ReviewStep).where(
                    ReviewStep.review_id == review.id,
                    ReviewStep.status == "pending")).scalars().all():
                rest.status = "skipped"
                rest.decided_at = now
                db.add(rest)
            tpl.review_state = "approved"
            tpl.approved_review_id = review.id
            tpl.approved_content_hash = review.content_hash
            tpl.review_version_id = review.template_version_id
        else:
            if review.state == "submitted":
                _transition(review, "reviewing")
            tpl.review_state = "reviewing"
    tpl.status_changed_at = now
    tpl.status_changed_by = user.id
    db.add(review); db.add(tpl)
    record_audit(db, request, f"template.review_{action}", "template_review", review.id,
                 summary={"template_id": tpl.id, "comment": comment[:500],
                          "forced": bool(force and review.submitted_by == user.id)})
    _commit(db)
    db.refresh(review)
    return _review_out(review, _steps(db, review.id), _comments(db, review.id))


def withdraw_review(db: Session, user, review_id: str, reason: str = "",
                    request=None) -> dict:
    stub = db.get(TemplateReview, review_id)
    if not stub:
        err(404, "REVIEW_NOT_FOUND", "审核流程不存在")
    # 先锁 template，避免与发布/建版本并发时把已发布模板回写为 draft。
    tpl = db.execute(
        select(Template).where(Template.id == stub.template_id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one_or_none()
    review = _load_review(db, review_id)
    if review.state not in ACTIVE_REVIEW_STATES:
        err(409, "REVIEW_NOT_ACTIVE", "审核流程已结束")
    if user.role != "system_admin" and review.submitted_by != user.id:
        err(403, "REVIEW_FORBIDDEN", "仅提交人或系统管理员可撤回审核")
    _transition(review, "withdrawn")
    review.decision_reason = reason[:1000] or "提交人撤回"
    review.decided_at = _now()
    _add_comment(db, review.id, user.id, "withdraw", review.decision_reason)
    if tpl:
        tpl.review_state = "withdrawn"
        if tpl.status == "review":
            tpl.status = "draft"
        tpl.status_changed_at = _now()
        tpl.status_changed_by = user.id
        db.add(tpl)
    db.add(review)
    record_audit(db, request, "template.review_withdraw", "template_review", review.id,
                 summary={"reason": reason})
    _commit(db)
    db.refresh(review)
    return _review_out(review, _steps(db, review.id), _comments(db, review.id))


def cancel_review(db: Session, user, review_id: str, reason: str = "",
                  request=None) -> dict:
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可取消审批")
    stub = db.get(TemplateReview, review_id)
    if not stub:
        err(404, "REVIEW_NOT_FOUND", "审核流程不存在")
    tpl = db.execute(
        select(Template).where(Template.id == stub.template_id)
        .with_for_update().execution_options(populate_existing=True)
    ).scalar_one_or_none()
    review = _load_review(db, review_id)
    if review.state not in ACTIVE_REVIEW_STATES:
        err(409, "REVIEW_NOT_ACTIVE", "审核流程已结束")
    _transition(review, "cancelled")
    review.decision_reason = reason[:1000] or "管理员取消"
    review.decided_at = _now()
    _add_comment(db, review.id, user.id, "cancel", review.decision_reason)
    if tpl:
        tpl.review_state = "cancelled"
        if tpl.status == "review":
            tpl.status = "draft"
        tpl.status_changed_at = _now()
        tpl.status_changed_by = user.id
        db.add(tpl)
    db.add(review)
    record_audit(db, request, "template.review_cancel", "template_review", review.id,
                 summary={"reason": reason})
    _commit(db)
    db.refresh(review)
    return _review_out(review, _steps(db, review.id), _comments(db, review.id))


def list_template_reviews(db: Session, tpl: Template) -> list[dict]:
    rows = db.execute(select(TemplateReview).where(TemplateReview.template_id == tpl.id)
                      .order_by(TemplateReview.created_at.desc())).scalars().all()
    return [_review_out(r, _steps(db, r.id), _comments(db, r.id)) for r in rows]


def get_review(db: Session, review_id: str) -> dict:
    review = db.get(TemplateReview, review_id)
    if not review:
        err(404, "REVIEW_NOT_FOUND", "审核流程不存在")
    return _review_out(review, _steps(db, review.id), _comments(db, review.id))


def list_tasks(db: Session, user, scope: str = "pending") -> list[dict]:
    expire_overdue(db)
    q = select(ReviewStep, TemplateReview, Template).join(
        TemplateReview, TemplateReview.id == ReviewStep.review_id).join(
        Template, Template.id == TemplateReview.template_id).where(
        ReviewStep.reviewer_id == user.id)
    if scope == "pending":
        q = q.where(ReviewStep.status == "pending",
                    TemplateReview.state.in_(ACTIVE_REVIEW_STATES))
    else:
        q = q.where(ReviewStep.status != "pending")
    rows = db.execute(q.order_by(TemplateReview.submitted_at.desc())).all()
    result = []
    for step, review, tpl in rows:
        result.append({
            "review_id": review.id, "step_id": step.id,
            "step_status": step.status, "review_state": review.state,
            "template_id": tpl.id, "template_name": tpl.template_name,
            "template_code": tpl.template_code, "version_id": review.template_version_id,
            "mode": review.mode, "required_approvals": review.required_approvals,
            "submitted_at": review.submitted_at, "due_at": review.due_at,
        })
    return result
