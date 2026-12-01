from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb

ORG_ROLES = {"owner", "admin", "member", "viewer"}
MEMBER_STATES = {"invited", "active", "suspended", "removed"}


class OrganizationMember(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "organization_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_organization_user"),
        Index("ix_org_member_user_status", "user_id", "status"),
    )

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="member", index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    invited_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    joined_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    invitation_token_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    invitation_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class QuotaPolicy(UUIDPkMixin, TimestampMixin, Base):
    """企业配额基础模型；本版本只做上限校验，不实现真实计费。"""

    __tablename__ = "quota_policies"
    __table_args__ = (UniqueConstraint("organization_id", name="uq_quota_organization"),)

    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    max_users: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_projects: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_documents: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_storage_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    max_api_calls_per_day: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    template_library: Mapped[str] = mapped_column(String(30), nullable=False, default="public")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    metadata_snapshot: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)


class UsageMetric(UUIDPkMixin, Base):
    """轻量用量事件，供配额与商业化统计；不替代正式计费系统。"""

    __tablename__ = "usage_metrics"
    __table_args__ = (
        Index("ix_usage_org_metric_period", "organization_id", "metric", "period"),
    )

    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    project_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    metric: Mapped[str] = mapped_column(String(60), nullable=False)
    value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    period: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    detail: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
