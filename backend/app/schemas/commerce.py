"""v1.5 交易 API 出入参：金额均为整数分。"""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ORMModel


class OrderCreateIn(BaseModel):
    plan_code: str = Field(min_length=1, max_length=40)
    organization_id: Optional[str] = None
    quantity: int = Field(default=1, ge=1, le=12)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)
    provider: str = Field(default="sandbox", max_length=40)


class OrderOut(ORMModel):
    id: str
    order_no: str
    user_id: str
    organization_id: Optional[str]
    plan_code: str
    status: str
    currency: str
    subtotal_cents: int
    discount_cents: int
    total_cents: int
    quantity: int
    provider: str
    expires_at: Optional[datetime]
    paid_at: Optional[datetime]
    canceled_at: Optional[datetime]
    created_at: datetime


class PaymentCreateIn(BaseModel):
    provider: str = Field(default="sandbox", max_length=40)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class PaymentOut(ORMModel):
    id: str
    payment_no: str
    order_no: str
    provider: str
    status: str
    amount_cents: int
    currency: str
    refunded_cents: int
    paid_at: Optional[datetime]
    failure_reason: str
    checkout: dict = Field(default_factory=dict)


class RefundCreateIn(BaseModel):
    amount_cents: int = Field(gt=0)
    reason: str = Field(default="", max_length=500)
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class RefundOut(ORMModel):
    id: str
    refund_no: str
    payment_no: str
    order_no: str
    amount_cents: int
    currency: str
    status: str
    reason: str
    provider: str
    provider_refund_no: Optional[str]
    requested_by: str
    processed_at: Optional[datetime]
    failure_reason: str
    created_at: datetime


class WebhookResult(BaseModel):
    event_id: str
    status: str
    event_type: str = ""
    payment_no: Optional[str] = None
    message: str = ""


class LedgerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    entry_type: str
    direction: str
    amount_cents: int
    currency: str
    order_id: Optional[str]
    payment_id: Optional[str]
    refund_id: Optional[str]
    subscription_id: Optional[str]
    actor_id: str
    detail: dict
    created_at: datetime


class SubscriptionActionIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class ReconciliationRunIn(BaseModel):
    auto_fix: bool = False
    run_id: Optional[str] = Field(default=None, max_length=36)


class ReconciliationRunOut(ORMModel):
    id: str
    run_no: str
    status: str
    trigger: str
    auto_fix: bool
    cursor: str
    checked_counts: dict = Field(default_factory=dict)
    finding_count: int
    fixed_count: int
    manual_count: int
    error: str
    detail: dict = Field(default_factory=dict)
    started_at: datetime
    finished_at: Optional[datetime]


class ReconciliationFindingOut(ORMModel):
    id: str
    run_id: str
    finding_type: str
    severity: str
    entity_type: str
    entity_id: str
    status: str
    evidence: dict = Field(default_factory=dict)
    action: str
    resolved_at: Optional[datetime]
    created_at: datetime
