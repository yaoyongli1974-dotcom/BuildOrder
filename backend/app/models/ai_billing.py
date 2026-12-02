"""v1.5.6 AI 商业计费模型：价格版本、调用账本、预算与对账修复记录。

金额单位统一为 micro-cents（1 分 = 1_000_000 micros），Token 为整数。
价格按「每 1K Token 的 micro-cents」保存，账单必须引用价格版本快照，
历史账单不得因后续调价而变化。
"""
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb

AI_CALL_STATES = {"pending", "succeeded", "failed", "timeout", "unknown", "canceled"}
AI_BILLING_STATES = {"reserved", "settled", "released", "unknown"}
AI_BUDGET_SCOPES = {"user", "organization", "global"}
AI_BUDGET_PERIODS = {"daily", "monthly"}


class AiPriceVersion(UUIDPkMixin, TimestampMixin, Base):
    """供应商模型价格版本；只追加，不原地修改已生效版本。"""

    __tablename__ = "ai_price_versions"
    __table_args__ = (
        UniqueConstraint("provider", "model", "version", name="uq_ai_price_provider_model_version"),
        Index("ix_ai_price_lookup", "provider", "model", "effective_at"),
    )

    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(String(60), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    input_price_micros_per_1k: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    output_price_micros_per_1k: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    effective_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)


class AiCall(UUIDPkMixin, TimestampMixin, Base):
    """一次供应商调用 = 一行账本；request_id 唯一，重复请求不得重复计费。"""

    __tablename__ = "ai_calls"
    __table_args__ = (
        Index("uq_ai_call_request", "request_id", unique=True),
        Index("ix_ai_call_user_time", "user_id", "created_at"),
        Index("ix_ai_call_org_time", "organization_id", "created_at"),
        Index("ix_ai_call_provider_time", "provider", "created_at"),
        Index("ix_ai_call_status", "status"),
        Index("ix_ai_call_billing", "billing_status"),
    )

    request_id: Mapped[str] = mapped_column(String(120), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"),
                                         nullable=False)
    organization_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True)
    project_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    document_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    provider_request_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    error_type: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provider_usage: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    billable_input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    billable_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    price_version_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("ai_price_versions.id", ondelete="SET NULL"), nullable=True)
    price_snapshot: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    estimated_cost_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    actual_cost_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    billed_cost_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    billing_status: Mapped[str] = mapped_column(String(20), nullable=False, default="reserved")
    result_summary: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AiBudget(UUIDPkMixin, TimestampMixin, Base):
    """预算行：调用前预留、成功后按实际结算、失败释放、unknown 继续占用。"""

    __tablename__ = "ai_budgets"
    __table_args__ = (
        UniqueConstraint("scope_type", "scope_id", "period", "period_start",
                         name="uq_ai_budget_scope_period"),
        Index("ix_ai_budget_scope", "scope_type", "scope_id", "period"),
    )

    scope_type: Mapped[str] = mapped_column(String(20), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    period: Mapped[str] = mapped_column(String(20), nullable=False, default="daily")
    period_start: Mapped[str] = mapped_column(String(10), nullable=False)
    limit_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    used_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reserved_micros: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)


class ReconciliationRun(UUIDPkMixin, Base):
    """对账任务运行记录：支持重复执行、断点游标与审计。"""

    __tablename__ = "reconciliation_runs"
    __table_args__ = (
        Index("uq_reconciliation_run_no", "run_no", unique=True),
        Index("ix_reconciliation_status", "status", "started_at"),
    )

    run_no: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    trigger: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    auto_fix: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cursor: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    checked_counts: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fixed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    manual_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReconciliationFinding(UUIDPkMixin, Base):
    """对账差异：保留原始证据；自动修复仅限确定性差异。"""

    __tablename__ = "reconciliation_findings"
    __table_args__ = (
        Index("ix_reconciliation_finding_run", "run_id", "status"),
        Index("ix_reconciliation_finding_entity", "entity_type", "entity_id"),
    )

    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reconciliation_runs.id", ondelete="CASCADE"), nullable=False)
    finding_type: Mapped[str] = mapped_column(String(60), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="warning")
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    entity_id: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    evidence: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    action: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
