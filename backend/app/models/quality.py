"""v2.0 P4：质量验收（检验批/材料/试验/验收）与审核签认模型。

设计说明：
- 检验批/材料/试验/验收都是「业务台账」，与资料（documents）通过 `source_document_id`
  单向引用，不复制资料内容；资料仍是唯一编辑载体。
- 审核任务 `approval_tasks` 每份资料每轮每步一条；`round` 随退回重提递增，
  （document_id, step_no, round）唯一，避免并发重复派发。
- 签认 `signature_records` 只记录**业务确认**（business_confirm），
  不代表电子签名法意义上的可靠电子签名。
"""
from typing import Optional

from sqlalchemy import (
    Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb

INSPECTION_CONCLUSIONS = ("pending", "pass", "fail")
MATERIAL_RECHECK_RESULTS = ("pending", "qualified", "unqualified")
TEST_RESULTS = ("pending", "qualified", "unqualified")
ACCEPTANCE_TYPES = ("self", "supervisor", "client", "archive")
ACCEPTANCE_CONCLUSIONS = ("pass", "fail", "conditional")
APPROVAL_STATUSES = ("pending", "in_progress", "approved", "returned", "cancelled")
APPROVAL_DECISIONS = ("approved", "returned")
SIGNATURE_KINDS = ("business_confirm",)


class InspectionBatch(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "inspection_batches"
    __table_args__ = (
        UniqueConstraint("project_id", "batch_no", name="uq_batch_no"),
        Index("ix_batch_project_node", "project_id", "structure_node_id"),
        Index("ix_batch_project_date", "project_id", "inspection_date"),
        Index("ix_batch_inspection_lot", "inspection_lot_item_id"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    structure_node_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("project_structure_nodes.id", ondelete="RESTRICT"), index=True)
    subitem_code: Mapped[str] = mapped_column(String(64), default="")
    batch_no: Mapped[str] = mapped_column(String(64), default="")
    quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), default="")
    inspection_date: Mapped[Optional[str]] = mapped_column(Date, nullable=True)
    conclusion: Mapped[str] = mapped_column(String(24), default="pending")
    conclusion_by: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    concluded_at: Mapped[Optional[str]] = mapped_column(DateTime, nullable=True)
    source_document_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    inspection_lot_item_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("inspection_lot_items.id", ondelete="SET NULL"), nullable=True)
    remark: Mapped[str] = mapped_column(String(1000), default="")
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class MaterialRecord(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "material_records"
    __table_args__ = (
        Index("ix_material_project_name", "project_id", "material_name"),
        Index("ix_material_project_node", "project_id", "structure_node_id"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    material_code: Mapped[str] = mapped_column(String(64), default="")
    material_name: Mapped[str] = mapped_column(String(255))
    batch_no: Mapped[str] = mapped_column(String(64), default="")
    supplier: Mapped[str] = mapped_column(String(255), default="")
    certificate_no: Mapped[str] = mapped_column(String(64), default="")
    arrival_date: Mapped[Optional[str]] = mapped_column(Date, nullable=True)
    recheck_required: Mapped[bool] = mapped_column(Boolean, default=False)
    recheck_result: Mapped[str] = mapped_column(String(24), default="pending")
    structure_node_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True)
    source_document_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    remark: Mapped[str] = mapped_column(String(1000), default="")
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class TestRecord(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "test_records"
    __table_args__ = (
        Index("ix_test_project_type", "project_id", "test_type"),
        Index("ix_test_project_material", "project_id", "material_record_id"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    test_type: Mapped[str] = mapped_column(String(64))
    specimen_no: Mapped[str] = mapped_column(String(64), default="")
    commissioned_at: Mapped[Optional[str]] = mapped_column(Date, nullable=True)
    reported_at: Mapped[Optional[str]] = mapped_column(Date, nullable=True)
    result: Mapped[str] = mapped_column(String(24), default="pending")
    lab_name: Mapped[str] = mapped_column(String(255), default="")
    structure_node_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True)
    material_record_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("material_records.id", ondelete="SET NULL"), nullable=True)
    source_document_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    remark: Mapped[str] = mapped_column(String(1000), default="")
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class AcceptanceRecord(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "acceptance_records"
    __table_args__ = (
        Index("ix_acceptance_project_type", "project_id", "acceptance_type"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    inspection_batch_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("inspection_batches.id", ondelete="CASCADE"), index=True)
    acceptance_type: Mapped[str] = mapped_column(String(32))
    conclusion: Mapped[str] = mapped_column(String(24))
    accepted_by: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    accepted_at: Mapped[Optional[str]] = mapped_column(DateTime, nullable=True)
    source_document_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    remark: Mapped[str] = mapped_column(String(1000), default="")
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class ApprovalTask(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "approval_tasks"
    __table_args__ = (
        UniqueConstraint("document_id", "step_no", "round", name="uq_approval_task_step"),
        Index("ix_approval_assignee", "assignee_id", "status"),
        Index("ix_approval_doc", "document_id", "step_no"),
        Index("ix_approval_project_status", "project_id", "status"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    document_version_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="SET NULL"), nullable=True)
    step_no: Mapped[int] = mapped_column(Integer, default=1)
    step_role: Mapped[str] = mapped_column(String(32))
    assignee_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    round: Mapped[int] = mapped_column(Integer, default=1)
    due_at: Mapped[Optional[str]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[str]] = mapped_column(DateTime, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")


class ApprovalRecord(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "approval_records"
    __table_args__ = (
        Index("ix_approval_record_task", "task_id"),
    )

    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("approval_tasks.id", ondelete="CASCADE"), index=True)
    decision: Mapped[str] = mapped_column(String(24))
    comment: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at: Mapped[Optional[str]] = mapped_column(DateTime, default=utcnow)
    document_version_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    round: Mapped[int] = mapped_column(Integer, default=1)


class SignatureRecord(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "signature_records"
    __table_args__ = (
        Index("ix_signature_document", "document_id"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    document_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="RESTRICT"))
    signer_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    signer_role: Mapped[str] = mapped_column(String(32), default="")
    signer_name: Mapped[str] = mapped_column(String(128), default="")
    signed_at: Mapped[Optional[str]] = mapped_column(DateTime, default=utcnow)
    signature_kind: Mapped[str] = mapped_column(String(24), default="business_confirm")
    evidence: Mapped[dict] = mapped_column(jsonb(), default=dict)
    revoked_at: Mapped[Optional[str]] = mapped_column(DateTime, nullable=True)
    revoked_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    revoke_reason: Mapped[str] = mapped_column(String(500), default="")
