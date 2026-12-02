"""v1.4 产品化模型：套餐权益、资料目录模板、质量检查、批量生成/导出、引导与 AI 建议。"""
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb

SUBSCRIPTION_STATES = {"trialing", "active", "past_due", "expired", "canceled"}
QUALITY_SEVERITIES = {"error", "warning", "info"}
QUALITY_ISSUE_STATES = {"open", "resolved", "ignored"}
JOB_STATES = {"queued", "running", "completed", "partial_failed", "failed", "cancelled"}


class Plan(UUIDPkMixin, TimestampMixin, Base):
    """可配置套餐；权益全部放在 features JSONB，业务逻辑不硬编码价格/名称。"""

    __tablename__ = "plans"

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    billing_period: Mapped[str] = mapped_column(String(20), nullable=False, default="month")
    trial_days: Mapped[int] = mapped_column(Integer, nullable=False, default=14)
    features: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Subscription(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        UniqueConstraint("organization_id", name="uq_subscription_organization"),
        UniqueConstraint("user_id", name="uq_subscription_user"),
        Index("ix_subscription_status", "status"),
    )

    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    plan_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="trialing", index=True)
    trial_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    period_start: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    period_end: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")


class SubscriptionEvent(UUIDPkMixin, Base):
    __tablename__ = "subscription_events"
    __table_args__ = (Index("ix_subscription_event_sub", "subscription_id", "created_at"),)

    subscription_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("subscriptions.id", ondelete="CASCADE"), nullable=False, index=True)
    event: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    to_status: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    plan_code: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    actor_id: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class CatalogTemplate(UUIDPkMixin, TimestampMixin, Base):
    """工程资料目录模板，按 code+version 不可变发布。"""

    __tablename__ = "catalog_templates"
    __table_args__ = (
        UniqueConstraint("code", "version", name="uq_catalog_code_version"),
        Index("ix_catalog_code_status", "code", "status"),
    )

    code: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    engineering_type: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    items: Mapped[list] = mapped_column(jsonb(), nullable=False, default=list)
    # v2.0：目录模板绑定标准与地区/专业，用于按工程自动匹配
    standard_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("standards.id", ondelete="SET NULL"), nullable=True, index=True)
    region_code: Mapped[str] = mapped_column(String(12), nullable=False, default="", index=True)
    professional_category: Mapped[str] = mapped_column(String(50), nullable=False, default="", index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class ProjectCatalog(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "project_catalogs"
    __table_args__ = (UniqueConstraint("project_id", name="uq_project_catalog"),)

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    catalog_id: Mapped[str] = mapped_column(String(36), nullable=False)
    catalog_code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    catalog_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    snapshot: Mapped[list] = mapped_column(jsonb(), nullable=False, default=list)
    applied_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")


class QualityRun(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "quality_runs"
    __table_args__ = (Index("ix_quality_run_project_created", "project_id", "created_at"),)

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True)
    scope: Mapped[str] = mapped_column(String(20), nullable=False, default="document")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    rule_version: Mapped[str] = mapped_column(String(20), nullable=False, default="1.4.0")
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    info_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class QualityIssue(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "quality_issues"
    __table_args__ = (
        Index("ix_quality_issue_project_status", "project_id", "status"),
        Index("ix_quality_issue_document", "document_id"),
    )

    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("quality_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    document_title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="error", index=True)
    rule_code: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    rule_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    field: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    suggestion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rule_version: Mapped[str] = mapped_column(String(20), nullable=False, default="1.4.0")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class GenerationJob(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "generation_jobs"
    __table_args__ = (
        Index("ix_generation_job_project_status", "project_id", "status"),
        Index("ix_generation_job_status_heartbeat", "status", "heartbeat_at"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    template_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    category_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    structure_node_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), unique=True, nullable=True)
    options: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    succeeded_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=1800)


class GenerationJobItem(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "generation_job_items"
    __table_args__ = (Index("ix_generation_item_job_status", "job_id", "status"),)

    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("generation_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    error_code: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class ExportBatch(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "export_batches"
    __table_args__ = (Index("ix_export_batch_project_created", "project_id", "created_at"),)

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    export_format: Mapped[str] = mapped_column(String(20), nullable=False, default="pdf")
    scope: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    succeeded_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    manifest: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class OnboardingState(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "onboarding_states"
    __table_args__ = (UniqueConstraint("user_id", name="uq_onboarding_user"),)

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    steps: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    current_step: Mapped[str] = mapped_column(String(40), nullable=False, default="create_project")
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AiSuggestion(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "ai_suggestions"
    __table_args__ = (Index("ix_ai_suggestion_document", "document_id", "status"),)

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    field: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    suggestion: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="heuristic")
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="local-rules")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    requested_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    decided_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    applied_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # v1.5 AI 治理：原始建议、人工最终值、来源引用、模型版本与上下文指纹。
    original_value: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decision_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_ref: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    model_version: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    context_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # v1.5.6：关联调用账本，重复 request_id 可直接返回既有建议且不重复计费。
    ai_call_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("ai_calls.id", ondelete="SET NULL"), nullable=True, index=True)

