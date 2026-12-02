"""v1.5 商业交易模型：订单、支付、退款、回调事件与账务流水。

金额一律使用整数「最小货币单位」（分），禁止浮点计算。
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime, ForeignKey, Index, Integer, String, Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb

ORDER_STATES = {"pending", "paid", "canceled", "expired", "refunded"}
PAYMENT_STATES = {"pending", "succeeded", "failed", "refunded", "partially_refunded"}
REFUND_STATES = {"pending", "unknown", "succeeded", "failed"}
WEBHOOK_STATES = {"received", "processed", "ignored", "failed", "rejected"}


class Order(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("uq_order_no", "order_no", unique=True),
        Index("uq_order_idempotency", "idempotency_key", unique=True),
        Index("ix_order_buyer_status", "user_id", "status"),
        Index("ix_order_org_status", "organization_id", "status"),
    )

    order_no: Mapped[str] = mapped_column(String(40), nullable=False)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True)
    plan_code: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    subtotal_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    discount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="sandbox")
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    canceled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)


class OrderItem(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "order_items"
    __table_args__ = (Index("ix_order_item_order", "order_id"),)

    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    plan_code: Mapped[str] = mapped_column(String(40), nullable=False)
    plan_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unit_price_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    billing_period: Mapped[str] = mapped_column(String(20), nullable=False, default="month")
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)


class Payment(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "payments"
    __table_args__ = (
        Index("uq_payment_no", "payment_no", unique=True),
        Index("uq_payment_idempotency", "idempotency_key", unique=True),
        Index("uq_payment_provider_no", "provider", "provider_payment_no", unique=True),
        Index("ix_payment_order", "order_id"),
        Index("ix_payment_status", "status"),
    )

    payment_no: Mapped[str] = mapped_column(String(40), nullable=False)
    order_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="sandbox")
    provider_payment_no: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    refunded_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    failure_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)


class Refund(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "refunds"
    __table_args__ = (
        Index("uq_refund_no", "refund_no", unique=True),
        Index("uq_refund_idempotency", "idempotency_key", unique=True),
        Index("uq_refund_provider_no", "provider", "provider_refund_no", unique=True),
        Index("ix_refund_payment", "payment_id"),
    )

    refund_no: Mapped[str] = mapped_column(String(40), nullable=False)
    payment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("payments.id", ondelete="CASCADE"), nullable=False)
    order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="sandbox")
    provider_refund_no: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    approved_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    failure_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)


class PaymentWebhookEvent(UUIDPkMixin, Base):
    """回调事件去重账本：(provider, event_id) 唯一，保证重复通知幂等。"""

    __tablename__ = "payment_webhook_events"
    __table_args__ = (
        Index("uq_webhook_provider_event", "provider", "event_id", unique=True),
        Index("ix_webhook_status", "status"),
    )

    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    event_id: Mapped[str] = mapped_column(String(120), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    payment_no: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="received")
    signature_valid: Mapped[bool] = mapped_column(default=False, nullable=False)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class CommerceLedger(UUIDPkMixin, Base):
    """不可变交易流水：每笔金额与权益变更都留痕，用于审计与对账。"""

    __tablename__ = "commerce_ledger"
    __table_args__ = (
        Index("ix_ledger_order", "order_id"),
        Index("ix_ledger_payment", "payment_id"),
        Index("ix_ledger_created", "created_at"),
        Index("uq_ledger_idempotency", "idempotency_key", unique=True),
    )

    entry_type: Mapped[str] = mapped_column(String(40), nullable=False)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    direction: Mapped[str] = mapped_column(String(10), nullable=False, default="in")
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    order_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    payment_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    refund_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    subscription_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    actor_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
