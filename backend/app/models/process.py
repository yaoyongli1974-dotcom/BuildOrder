"""v2.0 P2：施工工序、工序依赖与工序-资料规则。"""
from datetime import date
from typing import Optional

from sqlalchemy import (
    Boolean, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin
from app.core.database import Base
from app.models._types import jsonb

# 工序状态机：pending → in_progress → completed；paused/cancelled 为旁路
PROCESS_STATUSES = ("pending", "in_progress", "completed", "paused", "cancelled")
# 依赖类型（与 CPM 网络图一致）
DEPENDENCY_TYPES = ("finish_to_start", "start_to_start", "finish_to_finish")
# 规则触发点：工序开始 / 工序完成 / 检验批 / 手工
RULE_TRIGGERS = ("on_start", "on_finish", "on_inspection", "manual")


class ConstructionProcess(UUIDPkMixin, TimestampMixin, Base):
    """施工工序：工程实体的施工过程，是资料产生的驱动源。"""

    __tablename__ = "construction_processes"
    __table_args__ = (
        UniqueConstraint("project_id", "code", name="uq_process_project_code"),
        Index("ix_process_project_status", "project_id", "status"),
        Index("ix_process_project_node", "project_id", "structure_node_id"),
        Index("ix_process_project_stage", "project_id", "stage"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    stage: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    process_type: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    # 施工部位：指向工程结构树的 part/floor/zone 节点
    structure_node_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True)
    planned_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    planned_end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    actual_start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    actual_end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    responsible_user_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    attributes: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class ProcessDependency(UUIDPkMixin, TimestampMixin, Base):
    """工序依赖：process 依赖 depends_on（前置工序）。"""

    __tablename__ = "process_dependencies"
    __table_args__ = (
        UniqueConstraint("process_id", "depends_on_process_id", name="uq_process_dependency"),
        Index("ix_process_dep_process", "process_id"),
    )

    process_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("construction_processes.id", ondelete="CASCADE"),
        nullable=False, index=True)
    depends_on_process_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("construction_processes.id", ondelete="CASCADE"), nullable=False)
    dependency_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="finish_to_start")
    lag_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")


class ProcessDocumentRule(UUIDPkMixin, TimestampMixin, Base):
    """工序-资料规则：在某个触发点，为某目录节点生成一份资料计划项。"""

    __tablename__ = "process_document_rules"
    __table_args__ = (
        Index("ix_process_rule_project_active", "project_id", "active"),
        Index("ix_process_rule_process", "process_id"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    # 为空表示项目级规则（对所有工序生效）
    process_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("construction_processes.id", ondelete="SET NULL"), nullable=True)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="on_finish")
    category_code: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    template_code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    required_qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    offset_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    condition: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    standard_clause_refs: Mapped[list] = mapped_column(jsonb(), nullable=False, default=list)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
