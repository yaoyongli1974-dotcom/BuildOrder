"""v2.0 P2：资料计划、计划项与计划变更日志。

设计要点：
- 计划是「版本化快照」，生成时确定，后续人工调整通过计划项 + 变更日志留痕；
- 计划项是资料任务的唯一来源（catalog 静态 / process 工序驱动 / manual 手工补录）；
- `location_key` 用空串代替 NULL 参与唯一约束，避免 SQLite/PG 对 NULL 去重语义不一致。
"""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb

PLAN_STATUSES = ("draft", "active", "archived")
PLAN_ITEM_STATUSES = (
    "pending", "in_progress", "submitted", "approved", "waived", "not_applicable",
)
PLAN_ITEM_SOURCES = ("catalog", "process", "manual")
PLAN_CHANGE_ACTIONS = ("create", "update", "waive", "reopen", "regenerate", "delete")


class DocumentPlan(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "document_plans"
    __table_args__ = (
        UniqueConstraint("project_id", "code", "version", name="uq_document_plan_version"),
        Index("ix_document_plan_project_status", "project_id", "status"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    standard_set_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("standard_sets.id", ondelete="SET NULL"), nullable=True)
    catalog_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("catalog_templates.id", ondelete="SET NULL"), nullable=True)
    code: Mapped[str] = mapped_column(String(50), nullable=False, default="PLAN")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    summary: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    generated_by: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class DocumentPlanItem(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "document_plan_items"
    __table_args__ = (
        UniqueConstraint("plan_id", "category_code", "location_key", name="uq_plan_item"),
        Index("ix_plan_item_plan_status", "plan_id", "status"),
        Index("ix_plan_item_project_owner", "project_id", "owner_id"),
        Index("ix_plan_item_due", "plan_id", "due_date"),
    )

    plan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    category_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("document_categories.id", ondelete="SET NULL"), nullable=True)
    category_code: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    category_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    structure_node_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True)
    # structure_node_id 的空串镜像，保证唯一约束在 SQLite/PG 上行为一致
    location_key: Mapped[str] = mapped_column(String(36), nullable=False, default="")
    location_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    process_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("construction_processes.id", ondelete="SET NULL"), nullable=True)
    rule_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("process_document_rules.id", ondelete="SET NULL"), nullable=True)
    template_code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    required_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="catalog")
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    owner_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    document_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    waiver_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attributes: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)


class PlanChangeLog(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "plan_change_logs"
    __table_args__ = (Index("ix_plan_change_plan_created", "plan_id", "created_at"),)

    plan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    before: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    after: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    actor_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
