"""v1.5 商业交易闭环：订单、支付、退款、回调、权益开通与资金流水。

原则：
- 金额一律整数分，禁止浮点；
- 权益只在回调验签成功后开通，前端状态无效；
- 订单/支付/退款/回调键均唯一，重复请求幂等；
- 所有状态变更写 SubscriptionEvent 与 CommerceLedger，可追溯、可对账。
"""
from __future__ import annotations

import hashlib
import json
import socket
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Request
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import metrics
from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import ApiError, err
from app.models.ai_billing import AiBudget, AiCall, ReconciliationFinding, ReconciliationRun
from app.models.commerce import (
    CommerceLedger, Order, OrderItem, Payment, PaymentWebhookEvent, Refund,
)
from app.models.product import Subscription, SubscriptionEvent
from app.services import billing_service
from app.services.payment_adapters import (
    PaymentProvider, WebhookEnvelope, get_provider, new_no,
)

ORDER_TTL_MINUTES = 30
SUBSCRIPTION_DAYS = 30


RESERVED_REFUND_STATES = ("pending", "unknown")


def _ledger(db: Session, entry_type: str, amount_cents: int, *, direction: str = "in",
            order_id: str | None = None, payment_id: str | None = None,
            refund_id: str | None = None, subscription_id: str | None = None,
            actor_id: str = "", detail: dict | None = None,
            idempotency_key: str | None = None) -> CommerceLedger:
    """写资金流水；幂等键由数据库唯一约束兜底，重复写入返回既有行。

    使用 savepoint + flush，让并发唯一键冲突只回滚当前流水插入，不污染外层事务。
    """
    if idempotency_key:
        existing = db.execute(select(CommerceLedger).where(
            CommerceLedger.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            return existing
    row = CommerceLedger(
        entry_type=entry_type, direction=direction, amount_cents=int(amount_cents),
        currency="CNY", order_id=order_id, payment_id=payment_id, refund_id=refund_id,
        subscription_id=subscription_id, actor_id=actor_id or "", detail=detail or {},
        idempotency_key=idempotency_key,
    )
    if not idempotency_key:
        db.add(row)
        return row
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        existing = db.execute(select(CommerceLedger).where(
            CommerceLedger.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            return existing
        raise
    return row


def _lock(db: Session, model, row_id: str):
    return db.execute(select(model).where(model.id == row_id).with_for_update()).scalar_one_or_none()


def _check_org(db: Session, user, organization_id: Optional[str], role: str = "admin") -> None:
    if organization_id:
        from app.services.organization_service import check_org_access
        check_org_access(db, user, organization_id, role)


def _order_readable(db: Session, user, order: Order) -> None:
    if order.user_id == user.id or user.role == "system_admin":
        return
    if order.organization_id:
        _check_org(db, user, order.organization_id, "viewer")
        return
    err(403, "ORDER_FORBIDDEN", "无权访问该订单")


def _order_manageable(db: Session, user, order: Order) -> None:
    if order.user_id == user.id or user.role == "system_admin":
        return
    if order.organization_id:
        _check_org(db, user, order.organization_id, "admin")
        return
    err(403, "ORDER_FORBIDDEN", "无权操作该订单")


def _find_by_no(db: Session, model, no: str):
    return db.execute(select(model).where(model.order_no == no)).scalar_one_or_none() \
        if model is Order else db.execute(select(model).where(model.payment_no == no)).scalar_one_or_none()


def _owner_scope(order: Order) -> tuple[Optional[str], str]:
    return order.organization_id, order.user_id


def _subscription_for_order(db: Session, order: Order) -> Optional[Subscription]:
    org_id, user_id = _owner_scope(order)
    if org_id:
        return db.execute(select(Subscription).where(
            Subscription.organization_id == org_id)).scalar_one_or_none()
    return db.execute(select(Subscription).where(
        Subscription.user_id == user_id)).scalar_one_or_none()


# ---------- 订单 ----------

def create_order(db: Session, user, *, plan_code: str, organization_id: Optional[str] = None,
                 quantity: int = 1, idempotency_key: Optional[str] = None,
                 provider: str = "sandbox", request: Request | None = None) -> Order:
    if idempotency_key:
        existing = db.execute(select(Order).where(
            Order.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            if existing.user_id != user.id and user.role != "system_admin":
                err(403, "ORDER_FORBIDDEN", "幂等键已被其他账号使用")
            return existing
    _check_org(db, user, organization_id, "admin")
    get_provider(provider)
    billing_service.ensure_default_plans(db)
    plan = billing_service.get_plan(db, plan_code)
    if not plan.is_active:
        err(409, "PLAN_INACTIVE", "套餐已停用")
    if type(quantity) is not int or quantity < 1 or quantity > 12:
        err(422, "ORDER_QUANTITY_INVALID", "购买数量必须在 1-12 之间")
    subtotal = int(plan.price_cents) * quantity
    now = utcnow()
    order = Order(
        order_no=new_no("ORD"), user_id=user.id, organization_id=organization_id,
        plan_code=plan.code, status="pending", currency=plan.currency or "CNY",
        subtotal_cents=subtotal, discount_cents=0, total_cents=subtotal,
        quantity=quantity, idempotency_key=idempotency_key, provider=provider,
        expires_at=now + timedelta(minutes=ORDER_TTL_MINUTES),
        detail={"plan_name": plan.name, "billing_period": plan.billing_period},
    )
    db.add(order)
    try:
        # flush 就可能触发幂等键唯一约束；必须与 commit 一起捕获，否则并发请求会 500。
        db.flush()
        db.add(OrderItem(
            order_id=order.id, plan_code=plan.code, plan_name=plan.name, quantity=quantity,
            unit_price_cents=int(plan.price_cents), amount_cents=subtotal,
            billing_period=plan.billing_period, detail={"source": "plan_snapshot"},
        ))
        _ledger(db, "order_created", subtotal, order_id=order.id, actor_id=user.id,
                detail={"order_no": order.order_no, "plan_code": plan.code})
        db.commit()
    except IntegrityError:
        db.rollback()
        if idempotency_key:
            again = db.execute(select(Order).where(
                Order.idempotency_key == idempotency_key)).scalar_one_or_none()
            if again:
                return again
        err(409, "ORDER_CONFLICT", "订单创建冲突，请重试")
    db.refresh(order)
    if request is not None:
        record_audit(db, request, "commerce.order_create", "order", order.id,
                     organization_id, {"order_no": order.order_no, "total_cents": subtotal})
        db.commit()
    return order


def list_orders(db: Session, user, limit: int = 50) -> list[Order]:
    rows = db.execute(select(Order).where(Order.user_id == user.id).order_by(
        Order.created_at.desc()).limit(limit)).scalars().all()
    if user.role == "system_admin":
        return list(rows)
    org_ids = [r.organization_id for r in rows if r.organization_id]
    allowed = set()
    if org_ids:
        from app.services.organization_service import org_role
        for oid in set(org_ids):
            if org_role(db, user, oid):
                allowed.add(oid)
    return [r for r in rows if r.user_id == user.id or r.organization_id in allowed]


def get_order(db: Session, user, order_no: str) -> Order:
    order = _find_by_no(db, Order, order_no)
    if not order:
        err(404, "ORDER_NOT_FOUND", "订单不存在")
    _order_readable(db, user, order)
    return order


def cancel_order(db: Session, user, order_no: str, request: Request | None = None) -> Order:
    order = get_order(db, user, order_no)
    _order_manageable(db, user, order)
    order = _lock(db, Order, order.id)
    if order.status != "pending":
        err(409, "ORDER_NOT_CANCELABLE", "只有待支付订单可以取消",
            {"status": order.status})
    old = order.status
    order.status = "canceled"
    order.canceled_at = utcnow()
    _ledger(db, "order_canceled", order.total_cents, order_id=order.id,
            actor_id=user.id, detail={"order_no": order.order_no, "from": old})
    db.add(order)
    db.commit()
    db.refresh(order)
    if request is not None:
        record_audit(db, request, "commerce.order_cancel", "order", order.id,
                     order.organization_id, {"order_no": order.order_no})
        db.commit()
    return order


def expire_orders(db: Session) -> int:
    now = utcnow()
    rows = db.execute(select(Order).where(
        Order.status == "pending", Order.expires_at.is_not(None),
        Order.expires_at < now).with_for_update()).scalars().all()
    for order in rows:
        order.status = "expired"
        _ledger(db, "order_expired", order.total_cents, order_id=order.id,
                detail={"order_no": order.order_no})
    if rows:
        db.commit()
    return len(rows)


# ---------- 支付发起 ----------

def initiate_payment(db: Session, user, order_no: str, *, provider_name: str = "sandbox",
                     idempotency_key: Optional[str] = None,
                     request: Request | None = None) -> Payment:
    order = get_order(db, user, order_no)
    _order_manageable(db, user, order)
    order = _lock(db, Order, order.id)
    if order.status != "pending":
        err(409, "ORDER_NOT_PAYABLE", "订单不是待支付状态", {"status": order.status})
    if order.expires_at and order.expires_at <= utcnow():
        order.status = "expired"
        db.add(order)
        db.commit()
        err(409, "ORDER_EXPIRED", "订单已过期，请重新下单")
    provider = get_provider(provider_name)
    if idempotency_key:
        existing = db.execute(select(Payment).where(
            Payment.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            if existing.order_id != order.id:
                err(409, "PAYMENT_IDEMPOTENCY_CONFLICT", "幂等键已用于其他订单")
            return existing
    pending = db.execute(select(Payment).where(
        Payment.order_id == order.id, Payment.provider == provider.name,
        Payment.status.in_(["pending"])).order_by(Payment.created_at.desc())).scalar_one_or_none()
    if pending:
        return pending
    payment_no = new_no("PAY")
    intent = provider.create_payment(
        payment_no=payment_no, order_no=order.order_no, amount_cents=order.total_cents,
        currency=order.currency, idempotency_key=idempotency_key,
    )
    payment = Payment(
        payment_no=payment_no, order_id=order.id, provider=provider.name,
        provider_payment_no=intent.provider_payment_no, status="pending",
        amount_cents=order.total_cents, currency=order.currency,
        idempotency_key=idempotency_key, attempt_count=1, detail=intent.checkout,
    )
    db.add(payment)
    _ledger(db, "payment_initiated", order.total_cents, order_id=order.id,
            payment_id=payment.id, actor_id=user.id,
            detail={"payment_no": payment_no, "provider": provider.name})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if idempotency_key:
            again = db.execute(select(Payment).where(
                Payment.idempotency_key == idempotency_key)).scalar_one_or_none()
            if again:
                return again
        err(409, "PAYMENT_CONFLICT", "支付创建冲突，请重试")
    db.refresh(payment)
    if request is not None:
        record_audit(db, request, "commerce.payment_init", "payment", payment.id,
                     order.organization_id, {"payment_no": payment_no, "provider": provider.name})
        db.commit()
    return payment


def list_payments(db: Session, user, order_no: str) -> list[Payment]:
    order = get_order(db, user, order_no)
    return list(db.execute(select(Payment).where(
        Payment.order_id == order.id).order_by(Payment.created_at.desc())).scalars().all())


def list_refunds(db: Session, user, payment_no: str) -> list[Refund]:
    payment = get_payment(db, user, payment_no)
    return list(db.execute(select(Refund).where(
        Refund.payment_id == payment.id).order_by(Refund.created_at.desc())).scalars().all())


def get_payment(db: Session, user, payment_no: str) -> Payment:
    payment = _find_by_no(db, Payment, payment_no)
    if not payment:
        err(404, "PAYMENT_NOT_FOUND", "支付记录不存在")
    order = db.get(Order, payment.order_id)
    if order:
        _order_readable(db, user, order)
    elif not user.is_active or user.role != "system_admin":
        err(403, "PAYMENT_FORBIDDEN", "无权访问该支付记录")
    return payment


# ---------- 回调（验签 → 去重 → 状态机 → 权益） ----------

def _activate_subscription(db: Session, order: Order, payment: Payment,
                           request: Request | None = None) -> Optional[Subscription]:
    now = utcnow()
    sub = _subscription_for_order(db, order)
    if sub:
        prior = db.execute(select(SubscriptionEvent).where(
            SubscriptionEvent.subscription_id == sub.id,
            SubscriptionEvent.event == "payment_activated")).scalars().all()
        if any((e.detail or {}).get("payment_no") == payment.payment_no for e in prior):
            return sub  # 重复回调不重复延长周期
    if sub is None:
        sub = Subscription(
            organization_id=order.organization_id,
            user_id=None if order.organization_id else order.user_id,
            plan_code=order.plan_code, status="active", created_by=order.user_id,
            period_start=now, period_end=now + timedelta(days=SUBSCRIPTION_DAYS),
        )
        db.add(sub)
        db.flush()
        old = ""
    else:
        old = sub.status
        sub.plan_code = order.plan_code
        sub.status = "active"
        sub.trial_ends_at = None
        sub.cancel_at_period_end = False
        base = max(now, sub.period_end) if sub.period_end and sub.period_end > now else now
        sub.period_start = now
        sub.period_end = base + timedelta(days=SUBSCRIPTION_DAYS)
        db.add(sub)
    billing_service._record_event(
        db, sub, "payment_activated", old, actor_id=payment.id,
        detail={"payment_no": payment.payment_no, "order_no": order.order_no,
                "amount_cents": payment.amount_cents},
    )
    _ledger(db, "subscription_activated", 0, order_id=order.id, payment_id=payment.id,
            subscription_id=sub.id, actor_id=payment.id,
            detail={"plan_code": order.plan_code, "period_end": str(sub.period_end)},
            idempotency_key=f"subscription_activated:{payment.id}")
    if request is not None:
        record_audit(db, request, "commerce.subscription_activate", "subscription", sub.id,
                     order.organization_id, {"payment_no": payment.payment_no})
    return sub


def _payment_succeeded(db: Session, provider: PaymentProvider, env: WebhookEnvelope,
                       request: Request | None) -> None:
    payment = db.execute(select(Payment).where(
        Payment.payment_no == env.payment_no).with_for_update()).scalar_one_or_none()
    if not payment:
        err(404, "PAYMENT_NOT_FOUND", "回调指向的支付记录不存在")
    if payment.provider != provider.name:
        err(409, "WEBHOOK_PROVIDER_MISMATCH", "回调渠道与支付记录不一致")
    if env.amount_cents != payment.amount_cents or env.currency != payment.currency:
        err(409, "WEBHOOK_AMOUNT_MISMATCH", "回调金额与支付记录不一致")
    if payment.status in ("succeeded", "refunded", "partially_refunded"):
        # 重复成功回调不重复开通权益，但可能还有“退款先到、支付后到”的待结算退款。
        _settle_late_refunds(db, payment)
        return  # 重复成功回调：幂等，不重复开通
    if payment.status != "pending":
        err(409, "PAYMENT_STATE_CONFLICT", "支付状态不允许该回调", {"status": payment.status})
    payment.status = "succeeded"
    payment.paid_at = utcnow()
    provider_no = env.raw.get("provider_payment_no")
    if provider_no:
        payment.provider_payment_no = str(provider_no)[:120]
    db.add(payment)
    _ledger(db, "payment_succeeded", payment.amount_cents, order_id=payment.order_id,
            payment_id=payment.id, actor_id=provider.name,
            detail={"payment_no": payment.payment_no, "event_id": env.event_id},
            idempotency_key=f"payment_succeeded:{payment.id}")
    order = _lock(db, Order, payment.order_id)
    if order and order.status == "pending":
        order.status = "paid"
        order.paid_at = utcnow()
        db.add(order)
    if order:
        _activate_subscription(db, order, payment, request)
    _settle_late_refunds(db, payment)
    metrics.inc("payments_succeeded_total", {"provider": payment.provider})


def _payment_failed(db: Session, provider: PaymentProvider, env: WebhookEnvelope) -> None:
    payment = db.execute(select(Payment).where(
        Payment.payment_no == env.payment_no).with_for_update()).scalar_one_or_none()
    if not payment or payment.provider != provider.name:
        err(404, "PAYMENT_NOT_FOUND", "回调指向的支付记录不存在")
    if payment.status not in ("pending",):
        return
    payment.status = "failed"
    payment.failure_reason = env.reason[:500]
    db.add(payment)
    _ledger(db, "payment_failed", 0, order_id=payment.order_id, payment_id=payment.id,
            detail={"reason": env.reason[:200], "event_id": env.event_id},
            idempotency_key=f"payment_failed:{payment.id}")


def _mark_refund_failed(db: Session, refund: Refund, reason: str) -> None:
    """明确失败：释放资金占用并写不可覆盖的失败流水。"""
    if refund.status == "failed":
        return
    refund.status = "failed"
    refund.failure_reason = (reason or "provider_declined")[:500]
    refund.processed_at = utcnow()
    db.add(refund)
    _ledger(db, "refund_failed", 0, direction="out", order_id=refund.order_id,
            payment_id=refund.payment_id, refund_id=refund.id,
            detail={"refund_no": refund.refund_no, "reason": reason[:200]},
            idempotency_key=f"refund_failed:{refund.id}")
    metrics.inc("refunds_total", {"status": "failed"})


def _mark_refund_unknown(db: Session, refund: Refund, reason: str) -> None:
    """结果未知：资金持续占用，等待渠道核实；禁止自动释放或重复退款。"""
    if refund.status in ("succeeded", "failed"):
        return
    refund.status = "unknown"
    refund.failure_reason = (reason or "provider_result_unknown")[:500]
    refund.processed_at = None
    db.add(refund)
    _ledger(db, "refund_unknown", 0, direction="out", order_id=refund.order_id,
            payment_id=refund.payment_id, refund_id=refund.id,
            detail={"refund_no": refund.refund_no, "reason": reason[:200]},
            idempotency_key=f"refund_unknown:{refund.id}")
    metrics.inc("refunds_total", {"status": "unknown"})


def _settle_refund(db: Session, refund: Refund, *, provider_refund_no: str,
                   request: Request | None = None) -> None:
    # 无论同步还是回调路径，结算都必须先锁退款行，避免重复累加 refunded_cents。
    locked = _lock(db, Refund, refund.id)
    if locked is not None:
        refund = locked
    if refund.status == "succeeded":
        return
    payment = _lock(db, Payment, refund.payment_id)
    if payment is None:
        err(404, "PAYMENT_NOT_FOUND", "退款关联的支付记录不存在")
    if payment.status not in ("succeeded", "partially_refunded", "refunded"):
        # 乱序回调：渠道已退款成功但支付尚未本地入账。资金继续占用并保留渠道退款号，
        # 待支付成功回调到达后再结算；不得在未支付状态下累加 refunded_cents。
        refund.status = "unknown"
        refund.failure_reason = "payment_not_settled"
        if provider_refund_no:
            refund.provider_refund_no = provider_refund_no
        refund.processed_at = None
        db.add(refund)
        _ledger(db, "refund_unknown", 0, direction="out", order_id=refund.order_id,
                payment_id=payment.id, refund_id=refund.id,
                detail={"refund_no": refund.refund_no, "reason": "payment_not_settled"},
                idempotency_key=f"refund_unknown:{refund.id}")
        metrics.inc("refunds_total", {"status": "unknown"})
        return
    amount = int(refund.amount_cents)
    if int(payment.refunded_cents) + amount > int(payment.amount_cents):
        err(409, "REFUND_EXCEEDS_PAID", "退款结算将超过支付金额，已阻止",
            {"amount_cents": int(payment.amount_cents),
             "refunded_cents": int(payment.refunded_cents),
             "refund_cents": amount})
    refund.status = "succeeded"
    refund.provider_refund_no = provider_refund_no or None
    refund.processed_at = utcnow()
    db.add(refund)
    payment.refunded_cents = int(payment.refunded_cents) + amount
    metrics.inc("refunds_total", {"status": "succeeded"})
    payment.status = ("refunded" if payment.refunded_cents >= payment.amount_cents
                      else "partially_refunded")
    db.add(payment)
    _ledger(db, "refund_succeeded", amount, direction="out",
            order_id=refund.order_id, payment_id=payment.id, refund_id=refund.id,
            detail={"refund_no": refund.refund_no},
            idempotency_key=f"refund_succeeded:{refund.id}")
    order = db.get(Order, payment.order_id)
    if order and payment.status == "refunded":
        order.status = "refunded"
        db.add(order)
        sub = _subscription_for_order(db, order)
        if sub and sub.status in ("active", "trialing", "paused", "past_due"):
            old = sub.status
            sub.status = "canceled"
            sub.cancel_at_period_end = True
            sub.period_end = utcnow()
            db.add(sub)
            billing_service._record_event(
                db, sub, "refund_canceled", old, actor_id=refund.requested_by,
                detail={"refund_no": refund.refund_no, "payment_no": payment.payment_no})
            _ledger(db, "subscription_refunded", 0, order_id=order.id,
                    payment_id=payment.id, refund_id=refund.id,
                    subscription_id=sub.id, detail={"refund_no": refund.refund_no},
                    idempotency_key=f"subscription_refunded:{refund.id}")
    if request is not None:
        record_audit(db, request, "commerce.refund_settle", "refund", refund.id,
                     None, {"refund_no": refund.refund_no})


def _settle_late_refunds(db: Session, payment: Payment) -> None:
    """支付后到：结算渠道已成功但等待支付入账的退款。"""
    rows = db.execute(select(Refund).where(
        Refund.payment_id == payment.id,
        Refund.status == "unknown",
        Refund.failure_reason == "payment_not_settled",
    ).with_for_update()).scalars().all()
    for refund in rows:
        _settle_refund(
            db, refund,
            provider_refund_no=refund.provider_refund_no or f"late:{refund.refund_no}")


def _refund_succeeded(db: Session, provider: PaymentProvider, env: WebhookEnvelope,
                      request: Request | None) -> None:
    refund = None
    if env.provider_refund_no:
        refund = db.execute(select(Refund).where(
            Refund.provider == provider.name,
            Refund.provider_refund_no == env.provider_refund_no).with_for_update()
        ).scalar_one_or_none()
    if refund is None:
        refund = db.execute(select(Refund).join(Payment, Payment.id == Refund.payment_id).where(
            Payment.payment_no == env.payment_no, Refund.amount_cents == env.amount_cents,
            Refund.status.in_(["pending", "unknown", "failed"])).with_for_update()
        ).scalars().first()
    if not refund:
        err(404, "REFUND_NOT_FOUND", "回调指向的退款记录不存在")
    if refund.amount_cents != env.amount_cents:
        err(409, "WEBHOOK_REFUND_AMOUNT_MISMATCH", "退款回调金额不一致")
    _settle_refund(db, refund, provider_refund_no=env.provider_refund_no, request=request)


def _refund_failed(db: Session, provider: PaymentProvider, env: WebhookEnvelope) -> None:
    refund = db.execute(select(Refund).where(
        Refund.provider == provider.name,
        Refund.provider_refund_no == env.provider_refund_no).with_for_update()
    ).scalar_one_or_none()
    if refund is None and env.payment_no:
        refund = db.execute(select(Refund).join(
            Payment, Payment.id == Refund.payment_id).where(
            Payment.payment_no == env.payment_no,
            Refund.status.in_(RESERVED_REFUND_STATES)).with_for_update()
        ).scalars().first()
    if refund and refund.status in RESERVED_REFUND_STATES:
        _mark_refund_failed(db, refund, env.reason or "provider_declined")


def handle_webhook(db: Session, *, provider_name: str, raw_body: bytes,
                   headers: dict[str, str], request: Request | None = None) -> dict:
    """入站回调：验签 → 结构化解析 → 事件去重 → 幂等处理。"""
    provider = get_provider(provider_name)
    body_hash = hashlib.sha256(raw_body or b"").hexdigest()

    def reject(error: str, valid: bool, status: int, code: str, message: str, **details):
        event_id = body_hash[:40]
        exists = db.execute(select(PaymentWebhookEvent).where(
            PaymentWebhookEvent.provider == provider.name,
            PaymentWebhookEvent.event_id == event_id)).scalar_one_or_none()
        if exists is None:
            db.add(PaymentWebhookEvent(
                provider=provider.name, event_id=event_id, event_type="", status="rejected",
                signature_valid=valid, error=error[:500],
                payload={"raw_sha256": body_hash}, processed_at=utcnow()))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
        err(status, code, message, details or None)

    if not provider.verify_signature(raw_body, headers):
        reject("signature_invalid", False, 401, "WEBHOOK_SIGNATURE_INVALID", "回调验签失败")
    try:
        payload = json.loads((raw_body or b"").decode("utf-8"))
        env = provider.parse_event(payload)
    except (ValueError, UnicodeDecodeError) as exc:
        reject(str(exc), True, 400, "WEBHOOK_PAYLOAD_INVALID", "回调载荷结构非法",
               reason=str(exc)[:200])
    event = db.execute(select(PaymentWebhookEvent).where(
        PaymentWebhookEvent.provider == provider.name,
        PaymentWebhookEvent.event_id == env.event_id).with_for_update()).scalar_one_or_none()
    if event and event.status in ("processed", "ignored"):
        return {"event_id": env.event_id, "status": "ignored", "event_type": env.event_type,
                "payment_no": env.payment_no, "message": "重复回调已忽略"}
    if event and event.status == "processing":
        # 事件行就是并发抢占凭证：只有插入成功或条件更新成功的调用方可以处理。
        return {"event_id": env.event_id, "status": "ignored", "event_type": env.event_type,
                "payment_no": env.payment_no, "message": "回调正在处理，重复通知已忽略"}
    if event is None:
        event = PaymentWebhookEvent(
            provider=provider.name, event_id=env.event_id, event_type=env.event_type,
            payment_no=env.payment_no, status="processing", signature_valid=True,
            payload=env.raw, processed_at=utcnow())
        db.add(event)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {"event_id": env.event_id, "status": "ignored", "event_type": env.event_type,
                    "payment_no": env.payment_no, "message": "并发重复回调已忽略"}
    else:
        # 仅 failed/rejected/legacy received 可重试；条件更新保证同一事件只有一个处理者。
        claimed = db.execute(update(PaymentWebhookEvent).where(
            PaymentWebhookEvent.id == event.id,
            PaymentWebhookEvent.status.in_(("failed", "rejected", "received")),
        ).values(status="processing", error="", event_type=env.event_type,
                 payment_no=env.payment_no, signature_valid=True, payload=env.raw,
                 processed_at=utcnow()))
        db.commit()
        if claimed.rowcount != 1:
            return {"event_id": env.event_id, "status": "ignored", "event_type": env.event_type,
                    "payment_no": env.payment_no, "message": "回调正在处理，重复通知已忽略"}
        event = db.get(PaymentWebhookEvent, event.id)
    try:
        if env.event_type == "payment.succeeded":
            _payment_succeeded(db, provider, env, request)
        elif env.event_type == "payment.failed":
            _payment_failed(db, provider, env)
        elif env.event_type == "refund.succeeded":
            _refund_succeeded(db, provider, env, request)
        elif env.event_type == "refund.failed":
            _refund_failed(db, provider, env)
        event.status = "processed"
        event.processed_at = utcnow()
        db.add(event)
        db.commit()
    except ApiError as exc:
        event.status = "failed"
        event.error = f"{exc.code}: {exc.message}"[:500]
        db.add(event)
        db.commit()
        raise
    except Exception as exc:  # 允许渠道重试：failed 状态的事件不会被当作已完成去重
        db.rollback()
        event = db.get(PaymentWebhookEvent, event.id)
        if event:
            event.status = "failed"
            event.error = type(exc).__name__[:200]
            db.add(event)
            db.commit()
        raise
    return {"event_id": env.event_id, "status": "processed", "event_type": env.event_type,
            "payment_no": env.payment_no, "message": "回调已处理"}


# ---------- 退款 ----------

def request_refund(db: Session, user, payment_no: str, *, amount_cents: int,
                   reason: str = "", idempotency_key: str | None = None,
                   request: Request | None = None) -> Refund:
    payment = get_payment(db, user, payment_no)
    order = db.get(Order, payment.order_id)
    if order:
        _order_manageable(db, user, order)
    if payment.status not in ("succeeded", "partially_refunded", "refunded"):
        err(409, "PAYMENT_NOT_REFUNDABLE", "支付未完成，无法退款", {"status": payment.status})
    if type(amount_cents) is not int or amount_cents <= 0:
        err(422, "REFUND_AMOUNT_INVALID", "退款金额必须为正整数分")
    # 对同一支付加行锁，串行化并发退款申请；否则两个请求会读到相同余额并各自通过校验。
    # SQLite 忽略 FOR UPDATE，生产 PostgreSQL 上由真实行锁保证。
    locked = _lock(db, Payment, payment.id)
    if locked is not None:
        payment = locked
    if payment.status not in ("succeeded", "partially_refunded", "refunded"):
        err(409, "PAYMENT_NOT_REFUNDABLE", "支付未完成，无法退款", {"status": payment.status})
    # 幂等判定必须先于余额检查：同一幂等键重放时余额可能已被前一次成功退款扣光。
    if idempotency_key:
        existing = db.execute(select(Refund).where(
            Refund.idempotency_key == idempotency_key)).scalar_one_or_none()
        if existing:
            if existing.payment_id != payment.id or existing.amount_cents != amount_cents:
                err(409, "REFUND_IDEMPOTENCY_CONFLICT", "幂等键与退款内容不一致")
            return existing
    # 可退余额必须扣除 pending 退款，避免并发部分退款合计超过支付金额。
    pending_cents = int(db.execute(select(func.coalesce(func.sum(Refund.amount_cents), 0)).where(
        Refund.payment_id == payment.id,
        Refund.status.in_(RESERVED_REFUND_STATES))).scalar_one())
    remaining = (int(payment.amount_cents) - int(payment.refunded_cents)
                 - pending_cents)
    if amount_cents > remaining:
        err(409, "REFUND_EXCEEDS_PAID", "退款金额超出可退余额",
            {"remaining_cents": max(remaining, 0)})
    provider = get_provider(payment.provider)
    refund_no = new_no("RFD")
    refund = Refund(
        refund_no=refund_no, payment_id=payment.id, order_id=payment.order_id,
        amount_cents=amount_cents, currency=payment.currency, status="pending",
        reason=reason[:500], provider=provider.name, idempotency_key=idempotency_key,
        requested_by=user.id, detail={},
    )
    db.add(refund)
    db.flush()  # 先取得 UUID 主键，幂等流水键与 refund_id 才能稳定。
    _ledger(db, "refund_requested", amount_cents, direction="out", order_id=payment.order_id,
            payment_id=payment.id, refund_id=refund.id, actor_id=user.id,
            detail={"refund_no": refund_no},
            idempotency_key=f"refund_requested:{refund.id}")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if idempotency_key:
            again = db.execute(select(Refund).where(
                Refund.idempotency_key == idempotency_key)).scalar_one_or_none()
            if again:
                return again
        err(409, "REFUND_CONFLICT", "退款创建冲突，请重试")
    db.refresh(refund)
    # 沙箱适配器同步返回退款结果；同样通过幂等结算，不重复入账。
    # 渠道异常必须落 failed + refund_failed 流水，并把错误返回给调用方；
    # 同一幂等键的重放返回已记录结果，重试需使用新的幂等键。
    try:
        result = provider.refund(payment_no=payment.payment_no, refund_no=refund_no,
                                 amount_cents=amount_cents, reason=reason)
    except ApiError:
        _mark_refund_failed(db, refund, "provider_error")
        db.commit()
        raise
    except (TimeoutError, socket.timeout, ConnectionError):
        # 渠道结果未知：资金继续占用，进入待核实，不允许自动释放或立即重退。
        _mark_refund_unknown(db, refund, "provider_result_unknown")
        db.commit()
        db.refresh(refund)
        return refund
    except Exception:
        _mark_refund_failed(db, refund, "provider_error")
        db.commit()
        err(502, "REFUND_PROVIDER_ERROR",
            "退款渠道调用失败，已标记失败；请稍后使用新的幂等键重试")
    if result.status == "succeeded":
        _settle_refund(db, refund, provider_refund_no=result.provider_refund_no,
                       request=request)
    elif result.status == "unknown":
        _mark_refund_unknown(db, refund, "provider_result_unknown")
    else:
        _mark_refund_failed(db, refund, result.status or "provider_declined")
    db.commit()
    db.refresh(refund)
    if request is not None:
        record_audit(db, request, "commerce.refund_request", "refund", refund.id,
                     order.organization_id if order else None,
                     {"refund_no": refund_no, "amount_cents": amount_cents})
        db.commit()
    return refund


def get_refund(db: Session, user, refund_no: str) -> Refund:
    refund = db.execute(select(Refund).where(Refund.refund_no == refund_no)).scalar_one_or_none()
    if not refund:
        err(404, "REFUND_NOT_FOUND", "退款记录不存在")
    payment = db.get(Payment, refund.payment_id)
    if payment:
        get_payment(db, user, payment.payment_no)
    elif not user.role == "system_admin":
        err(403, "REFUND_FORBIDDEN", "无权访问该退款")
    return refund


# ---------- 订阅管理 ----------

def _find_subscription(db: Session, user, organization_id: Optional[str]) -> Subscription:
    sub = billing_service.find_subscription(
        db, organization_id, None if organization_id else user.id)
    if not sub:
        err(404, "SUBSCRIPTION_NOT_FOUND", "当前没有订阅")
    return sub


def pause_subscription(db: Session, user, organization_id: Optional[str] = None,
                       request: Request | None = None) -> Subscription:
    _check_org(db, user, organization_id, "admin")
    sub = _find_subscription(db, user, organization_id)
    sub = _lock(db, Subscription, sub.id)
    if sub.status != "active":
        err(409, "SUBSCRIPTION_NOT_PAUSABLE", "只有生效中的订阅可以暂停")
    old = sub.status
    sub.status = "paused"
    db.add(sub)
    billing_service._record_event(db, sub, "subscription_paused", old, actor_id=user.id)
    _ledger(db, "subscription_paused", 0, subscription_id=sub.id, actor_id=user.id)
    db.commit()
    if request is not None:
        record_audit(db, request, "commerce.subscription_pause", "subscription", sub.id,
                     organization_id, {"plan_code": sub.plan_code})
        db.commit()
    db.refresh(sub)
    return sub


def resume_subscription(db: Session, user, organization_id: Optional[str] = None,
                        request: Request | None = None) -> Subscription:
    _check_org(db, user, organization_id, "admin")
    sub = _find_subscription(db, user, organization_id)
    sub = _lock(db, Subscription, sub.id)
    if sub.status != "paused":
        err(409, "SUBSCRIPTION_NOT_RESUMABLE", "只有暂停中的订阅可以恢复")
    old = sub.status
    now = utcnow()
    sub.status = "active" if (not sub.period_end or sub.period_end > now) else "expired"
    db.add(sub)
    billing_service._record_event(db, sub, "subscription_resumed", old, actor_id=user.id)
    _ledger(db, "subscription_resumed", 0, subscription_id=sub.id, actor_id=user.id)
    db.commit()
    if request is not None:
        record_audit(db, request, "commerce.subscription_resume", "subscription", sub.id,
                     organization_id, {"status": sub.status})
        db.commit()
    db.refresh(sub)
    return sub


def expire_subscriptions(db: Session) -> int:
    now = utcnow()
    rows = db.execute(select(Subscription).where(
        Subscription.status.in_(["active", "trialing", "past_due", "paused"]),
        Subscription.period_end.is_not(None),
        Subscription.period_end <= now).with_for_update()).scalars().all()
    for sub in rows:
        old = sub.status
        sub.status = "expired"
        db.add(sub)
        billing_service._record_event(db, sub, "subscription_expired", old,
                                      detail={"period_end": str(sub.period_end)})
        _ledger(db, "subscription_expired", 0, subscription_id=sub.id)
    if rows:
        db.commit()
    return len(rows)


def run_scheduled_tasks(db: Session) -> dict:
    """定时任务入口：订单过期 + 订阅到期 + 僵死回调恢复，供 cron/CI 调用。"""
    cutoff = utcnow() - timedelta(minutes=15)
    stale = db.execute(update(PaymentWebhookEvent).where(
        PaymentWebhookEvent.status == "processing",
        PaymentWebhookEvent.processed_at < cutoff,
    ).values(status="failed", error="stale_processing_reset"))
    db.commit()
    return {"orders_expired": expire_orders(db),
            "subscriptions_expired": expire_subscriptions(db),
            "stale_webhooks_reset": stale.rowcount}


# ---------- 对账 ----------

def reconciliation_report(db: Session) -> dict:
    orders = dict(db.execute(select(Order.status, func.count(Order.id)).group_by(
        Order.status)).all())
    payments = dict(db.execute(select(Payment.status, func.count(Payment.id)).group_by(
        Payment.status)).all())
    refunds = dict(db.execute(select(Refund.status, func.count(Refund.id)).group_by(
        Refund.status)).all())
    paid_sum = int(db.execute(select(func.coalesce(func.sum(Payment.amount_cents), 0)).where(
        Payment.status.in_(["succeeded", "refunded", "partially_refunded"]))).scalar_one())
    refund_sum = int(db.execute(select(func.coalesce(func.sum(Refund.amount_cents), 0)).where(
        Refund.status == "succeeded")).scalar_one())
    ledger_paid_sum = int(db.execute(select(func.coalesce(
        func.sum(CommerceLedger.amount_cents), 0)).where(
        CommerceLedger.entry_type == "payment_succeeded")).scalar_one())
    ledger_refund_sum = int(db.execute(select(func.coalesce(
        func.sum(CommerceLedger.amount_cents), 0)).where(
        CommerceLedger.entry_type == "refund_succeeded")).scalar_one())
    paid_orders_without_payment = db.execute(select(Order.id).where(
        Order.status == "paid", ~Order.id.in_(select(Payment.order_id).where(
            Payment.status == "succeeded")))).scalars().all()
    succeeded_without_order = db.execute(select(Payment.id).where(
        Payment.status == "succeeded", ~Payment.id.in_(select(CommerceLedger.payment_id).where(
            CommerceLedger.entry_type == "payment_succeeded")))).scalars().all()
    succeeded_refunds_without_ledger = db.execute(select(Refund.id).where(
        Refund.status == "succeeded", ~Refund.id.in_(select(CommerceLedger.refund_id).where(
            CommerceLedger.entry_type == "refund_succeeded")))).scalars().all()
    over_refunded_payments = db.execute(select(Payment.id).where(
        Payment.refunded_cents > Payment.amount_cents)).scalars().all()
    unknown_refunds = db.execute(select(Refund.id).where(
        Refund.status == "unknown")).scalars().all()
    ai_settled_cost = int(db.execute(select(func.coalesce(
        func.sum(AiCall.billed_cost_micros), 0)).where(
        AiCall.billing_status == "settled")).scalar_one())
    return {
        "orders_by_status": orders, "payments_by_status": payments,
        "refunds_by_status": refunds,
        "paid_cents": paid_sum, "refunded_cents": refund_sum,
        "net_cents": paid_sum - refund_sum,
        "ledger_paid_cents": ledger_paid_sum,
        "ledger_refunded_cents": ledger_refund_sum,
        "paid_ledger_mismatch": ledger_paid_sum != paid_sum,
        "refund_ledger_mismatch": ledger_refund_sum != refund_sum,
        "paid_orders_without_payment": paid_orders_without_payment,
        "succeeded_payments_without_ledger": succeeded_without_order,
        "succeeded_refunds_without_ledger": succeeded_refunds_without_ledger,
        "over_refunded_payments": over_refunded_payments,
        "unknown_refunds": unknown_refunds,
        "ai_settled_cost_micros": ai_settled_cost,
        "consistent": not (paid_orders_without_payment or succeeded_without_order
                           or succeeded_refunds_without_ledger or over_refunded_payments
                           or ledger_paid_sum != paid_sum
                           or ledger_refund_sum != refund_sum),
    }


# ---------- 可重复执行的对账任务（v1.5.6） ----------

RECONCILIATION_CHECKS = (
    "payment_ledger", "refund_ledger", "refund_amount", "refund_reserved",
    "subscription_lifecycle", "ai_billing",
)


def _record_finding(db: Session, run: ReconciliationRun, finding_type: str, *,
                    severity: str, entity_type: str, entity_id: str,
                    evidence: dict, action: str = "", status: str = "manual") -> None:
    db.add(ReconciliationFinding(
        run_id=run.id, finding_type=finding_type, severity=severity,
        entity_type=entity_type, entity_id=entity_id, evidence=evidence,
        action=action, status=status, resolved_at=utcnow() if status == "fixed" else None,
    ))
    run.finding_count = int(run.finding_count) + 1
    if status == "fixed":
        run.fixed_count = int(run.fixed_count) + 1
    else:
        run.manual_count = int(run.manual_count) + 1


def _check_payment_ledger(db: Session, run: ReconciliationRun, auto_fix: bool) -> int:
    rows = db.execute(select(Payment).where(
        Payment.status.in_(["succeeded", "refunded", "partially_refunded"]))).scalars().all()
    checked = 0
    for payment in rows:
        checked += 1
        exists = db.execute(select(CommerceLedger.id).where(
            CommerceLedger.entry_type == "payment_succeeded",
            CommerceLedger.payment_id == payment.id)).first()
        if exists:
            continue
        if auto_fix:
            _ledger(db, "payment_succeeded", payment.amount_cents,
                    order_id=payment.order_id, payment_id=payment.id,
                    actor_id="reconciliation",
                    detail={"payment_no": payment.payment_no, "backfilled": True},
                    idempotency_key=f"payment_succeeded:{payment.id}")
            _record_finding(db, run, "payment_ledger_missing", severity="high",
                            entity_type="payment", entity_id=payment.id,
                            evidence={"payment_no": payment.payment_no,
                                      "amount_cents": payment.amount_cents},
                            action="backfilled payment_succeeded ledger", status="fixed")
        else:
            _record_finding(db, run, "payment_ledger_missing", severity="high",
                            entity_type="payment", entity_id=payment.id,
                            evidence={"payment_no": payment.payment_no,
                                      "amount_cents": payment.amount_cents})
    return checked


def _check_refund_ledger(db: Session, run: ReconciliationRun, auto_fix: bool) -> int:
    rows = db.execute(select(Refund).where(Refund.status == "succeeded")).scalars().all()
    checked = 0
    for refund in rows:
        checked += 1
        exists = db.execute(select(CommerceLedger.id).where(
            CommerceLedger.entry_type == "refund_succeeded",
            CommerceLedger.refund_id == refund.id)).first()
        if exists:
            continue
        if auto_fix:
            _ledger(db, "refund_succeeded", refund.amount_cents, direction="out",
                    order_id=refund.order_id, payment_id=refund.payment_id,
                    refund_id=refund.id, actor_id="reconciliation",
                    detail={"refund_no": refund.refund_no, "backfilled": True},
                    idempotency_key=f"refund_succeeded:{refund.id}")
            _record_finding(db, run, "refund_ledger_missing", severity="high",
                            entity_type="refund", entity_id=refund.id,
                            evidence={"refund_no": refund.refund_no,
                                      "amount_cents": refund.amount_cents},
                            action="backfilled refund_succeeded ledger", status="fixed")
        else:
            _record_finding(db, run, "refund_ledger_missing", severity="high",
                            entity_type="refund", entity_id=refund.id,
                            evidence={"refund_no": refund.refund_no,
                                      "amount_cents": refund.amount_cents})
    return checked


def _check_refund_amount(db: Session, run: ReconciliationRun, auto_fix: bool) -> int:
    rows = db.execute(select(Payment).where(
        Payment.refunded_cents > Payment.amount_cents)).scalars().all()
    for payment in rows:
        _record_finding(db, run, "refund_exceeds_paid", severity="critical",
                        entity_type="payment", entity_id=payment.id,
                        evidence={"amount_cents": int(payment.amount_cents),
                                  "refunded_cents": int(payment.refunded_cents)})
    return len(rows)


def _check_refund_reserved(db: Session, run: ReconciliationRun, auto_fix: bool) -> int:
    cutoff = utcnow() - timedelta(minutes=30)
    rows = db.execute(select(Refund).where(
        Refund.status.in_(RESERVED_REFUND_STATES),
        Refund.created_at <= cutoff)).scalars().all()
    for refund in rows:
        _record_finding(db, run, "refund_requires_verification", severity="high",
                        entity_type="refund", entity_id=refund.id,
                        evidence={"refund_no": refund.refund_no, "status": refund.status,
                                  "amount_cents": int(refund.amount_cents),
                                  "created_at": str(refund.created_at)},
                        action="manual channel verification required; funds stay reserved")
    return len(rows)


def _check_subscription_lifecycle(db: Session, run: ReconciliationRun,
                                  auto_fix: bool) -> int:
    now = utcnow()
    expired = db.execute(select(Subscription).where(
        Subscription.status.in_(["active", "trialing", "past_due", "paused"]),
        Subscription.period_end.is_not(None),
        Subscription.period_end <= now).with_for_update()).scalars().all()
    for sub in expired:
        if auto_fix:
            old = sub.status
            sub.status = "expired"
            db.add(sub)
            billing_service._record_event(
                db, sub, "subscription_expired", old,
                detail={"period_end": str(sub.period_end), "reconciled": True})
            _ledger(db, "subscription_expired", 0, subscription_id=sub.id,
                    actor_id="reconciliation",
                    idempotency_key=f"subscription_expired:{sub.id}:{sub.period_end}")
            _record_finding(db, run, "subscription_expired", severity="medium",
                            entity_type="subscription", entity_id=sub.id,
                            evidence={"period_end": str(sub.period_end)},
                            action="marked expired", status="fixed")
        else:
            _record_finding(db, run, "subscription_expired", severity="medium",
                            entity_type="subscription", entity_id=sub.id,
                            evidence={"period_end": str(sub.period_end)})
    active = db.execute(select(Subscription).where(
        Subscription.status.in_(["active", "trialing"]))).scalars().all()
    for sub in active:
        events = db.execute(select(SubscriptionEvent.event).where(
            SubscriptionEvent.subscription_id == sub.id,
            SubscriptionEvent.event.in_(["payment_activated", "trial_started"]))).first()
        if not events:
            _record_finding(db, run, "entitlement_without_source", severity="high",
                            entity_type="subscription", entity_id=sub.id,
                            evidence={"plan_code": sub.plan_code, "status": sub.status})
    return len(expired) + len(active)


def _check_ai_billing(db: Session, run: ReconciliationRun, auto_fix: bool) -> int:
    rows = db.execute(select(AiCall)).scalars().all()
    for call in rows:
        if call.billing_status == "settled" and int(call.billed_cost_micros or 0) != int(
                call.actual_cost_micros or 0):
            _record_finding(db, run, "ai_cost_mismatch", severity="high",
                            entity_type="ai_call", entity_id=call.id,
                            evidence={"billed_cost_micros": int(call.billed_cost_micros or 0),
                                      "actual_cost_micros": int(call.actual_cost_micros or 0)})
        if int(call.billed_cost_micros or 0) > 0 and not call.price_version_id:
            _record_finding(db, run, "ai_price_snapshot_missing", severity="critical",
                            entity_type="ai_call", entity_id=call.id,
                            evidence={"provider": call.provider, "model": call.model,
                                      "billed_cost_micros": int(call.billed_cost_micros)})
        if call.status == "unknown" and call.created_at <= utcnow() - timedelta(minutes=30):
            _record_finding(db, run, "ai_unknown_call", severity="medium",
                            entity_type="ai_call", entity_id=call.id,
                            evidence={"provider": call.provider, "model": call.model,
                                      "provider_request_id": call.provider_request_id})
    # 预算占用必须能由未结算调用解释；差额说明预算泄漏或重复结算。
    pending_calls = db.execute(select(AiCall).where(
        AiCall.billing_status.in_(("reserved", "unknown")))).scalars().all()
    for budget in db.execute(select(AiBudget)).scalars().all():
        try:
            if budget.period == "monthly":
                start = datetime.strptime(budget.period_start, "%Y-%m")
            else:
                start = datetime.strptime(budget.period_start, "%Y-%m-%d")
        except ValueError:
            start = datetime(1970, 1, 1)
        expected = 0
        for call in pending_calls:
            if call.created_at < start:
                continue
            if budget.scope_type == "user" and call.user_id != budget.scope_id:
                continue
            if budget.scope_type == "organization" and call.organization_id != budget.scope_id:
                continue
            if budget.scope_type == "global":
                pass
            elif budget.scope_type not in {"user", "organization"}:
                continue
            expected += int(call.estimated_cost_micros or 0)
        actual = int(budget.reserved_micros or 0)
        if actual != expected:
            _record_finding(
                db, run, "ai_budget_leak", severity="high",
                entity_type="ai_budget", entity_id=budget.id,
                evidence={"scope_type": budget.scope_type, "scope_id": budget.scope_id,
                          "period": budget.period, "period_start": budget.period_start,
                          "reserved_micros": actual, "expected_micros": expected},
                action="manual review: reserved budget does not match unsettled calls",
                status="manual")
    return len(rows)


CHECK_FUNCS = {
    "payment_ledger": _check_payment_ledger,
    "refund_ledger": _check_refund_ledger,
    "refund_amount": _check_refund_amount,
    "refund_reserved": _check_refund_reserved,
    "subscription_lifecycle": _check_subscription_lifecycle,
    "ai_billing": _check_ai_billing,
}


def run_reconciliation(db: Session, *, trigger: str = "manual", auto_fix: bool = False,
                       run_id: str | None = None, actor_id: str = "") -> ReconciliationRun:
    """可重复执行、可断点恢复的对账任务。

    每个检查完成后立即把检查名写入 run.detail.checks 并提交；进程中断后可用
    同一 run_id 继续，已完成的检查不会重复执行。所有修复动作本身幂等。
    """
    if run_id:
        run = db.get(ReconciliationRun, run_id)
        if run is None:
            err(404, "RECONCILIATION_RUN_NOT_FOUND", "对账任务不存在")
        if run.status == "completed":
            return run
        run.status = "running"
        db.add(run)
        db.commit()
    else:
        run = ReconciliationRun(
            run_no=new_no("REC"), status="running", trigger=trigger[:40],
            auto_fix=bool(auto_fix), cursor="", checked_counts={}, detail={"checks": []},
        )
        db.add(run)
        db.commit()
        db.refresh(run)
    completed = set((run.detail or {}).get("checks") or [])
    try:
        for name in RECONCILIATION_CHECKS:
            if name in completed:
                continue
            checked = CHECK_FUNCS[name](db, run, bool(run.auto_fix))
            counts = dict(run.checked_counts or {})
            counts[name] = int(checked)
            run.checked_counts = counts
            run.cursor = name
            detail = dict(run.detail or {})
            detail["checks"] = list(completed) + [name]
            run.detail = detail
            db.add(run)
            db.commit()
            completed.add(name)
        run.status = "completed"
        run.finished_at = utcnow()
        run.cursor = ""
        db.add(run)
        db.commit()
        metrics.inc("reconciliation_runs_total", {"status": "completed"})
        metrics.gauge("reconciliation_manual_findings", int(run.manual_count or 0))
    except Exception as exc:
        db.rollback()
        run = db.get(ReconciliationRun, run.id)
        if run:
            run.status = "failed"
            run.error = str(exc)[:1000]
            run.finished_at = utcnow()
            db.add(run)
            db.commit()
            metrics.inc("reconciliation_runs_total", {"status": "failed"})
        raise
    db.refresh(run)
    return run
