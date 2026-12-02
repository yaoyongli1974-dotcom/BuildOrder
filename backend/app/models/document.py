from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb


class DocumentCategory(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "document_categories"
    __table_args__ = (Index("ix_category_project_parent", "project_id", "parent_id"),)

    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("document_categories.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # v2.0：目录语义化（全部可空/默认，历史目录不产生计划）
    catalog_node_code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    required_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    default_template_code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    standard_clause_refs: Mapped[list] = mapped_column(jsonb(), nullable=False, default=list)


class Document(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_document_project_category", "project_id", "category_id"),
        Index("ix_document_project_status", "project_id", "status"),
    )

    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    category_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("document_categories.id", ondelete="SET NULL"), nullable=True)
    template_id: Mapped[str] = mapped_column(String(36), ForeignKey("templates.id", ondelete="RESTRICT"), nullable=False, index=True)
    template_version_id: Mapped[str] = mapped_column(String(36), ForeignKey("template_versions.id", ondelete="RESTRICT"), nullable=False)
    structure_node_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("project_structure_nodes.id", ondelete="SET NULL"), nullable=True)
    # v2.0 P3：由资料计划项生成的资料回指（NULL = 计划外/手工资料）
    plan_item_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)  # draft | editing | completed | archived
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 乐观锁版本号
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(36), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # 预留审核/签认/流程扩展字段，MVP 不使用
    workflow_state: Mapped[str] = mapped_column(String(50), nullable=False, default="none")
    stale_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class DocumentData(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "document_data"

    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    data: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)  # 结构化字段值
    cells: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)  # 结构化单元格数据
    computed: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)  # 自动填充结果
    formula_results: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    formula_errors: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    # v1.3 增量计算缓存：必须与 formula_context 绑定，跨版本/跨公式禁止复用。
    formula_cache: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    formula_context: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class DocumentVersion(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "version", name="uq_document_version"),)

    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    data: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    cells: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    computed: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    formula_results: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    formula_errors: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    template_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    change_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)


RELATION_CODES = ("basis", "supports", "summarizes", "attachment", "prerequisite", "corrects", "copy")
# 参与「先后/依据」环检测的编码
ORDERED_RELATION_CODES = ("basis", "supports", "summarizes", "prerequisite")


class DocumentRelation(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "document_relations"
    __table_args__ = (
        Index("ix_relation_from_code", "from_document_id", "relation_code"),
        Index("ix_relation_to_code", "to_document_id", "relation_code"),
    )

    from_document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    to_document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    relation_type: Mapped[str] = mapped_column(String(30), nullable=False, default="copy")
    # v2.0 P3：业务语义关联（历史 copy 关系已回填 relation_code='copy'）
    relation_code: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    meta: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")


class DocumentMigration(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "document_migrations"

    document_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    source_template_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    target_template_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_data_version: Mapped[int] = mapped_column(Integer, nullable=False)
    target_data_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    operator_id: Mapped[str] = mapped_column(String(36), nullable=False)
    migration_mapping: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    migration_status: Mapped[str] = mapped_column(String(20), nullable=False, default="preview", index=True)
    validation_result: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    error_details: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
