from datetime import datetime
from typing import Optional

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb


class Template(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "templates"

    template_code: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    template_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    professional_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    applicable_region: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    standard_reference: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)  # draft | active | archived
    source_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # v1.2 标准模板治理：分类、标准、生命周期与可见性
    document_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    project_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    standard_code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    standard_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    standard_version: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    # v2.0：引用标准主数据（可空，保留上方自由文本字段兼容历史数据）
    standard_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("standards.id", ondelete="SET NULL"), nullable=True, index=True)
    standard_effective_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    standard_expiry_date: Mapped[Optional[datetime]] = mapped_column(Date, nullable=True)
    keywords: Mapped[str] = mapped_column(Text, nullable=False, default="")
    applicable_scope: Mapped[str] = mapped_column(Text, nullable=False, default="")
    visibility: Mapped[str] = mapped_column(String(20), nullable=False, default="public", index=True)
    status_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status_changed_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # v1.3 审核会签：审核状态独立于生命周期，发布必须绑定已批准的内容快照。
    review_state: Mapped[str] = mapped_column(String(20), nullable=False, default="none", index=True)
    review_version_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    approved_review_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    approved_content_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # v1.4 模板中心：标签/适用阶段/资料类别/使用说明，均参与检索与筛选。
    tags: Mapped[str] = mapped_column(Text, nullable=False, default="")
    stages: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    document_category: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    usage_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")


class TemplateVersion(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "template_versions"
    __table_args__ = (UniqueConstraint("template_id", "version", name="uq_template_version"),)

    template_id: Mapped[str] = mapped_column(String(36), ForeignKey("templates.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    field_schema: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    table_layout: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    validation_rules: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    print_config: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    formulas: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    metadata_snapshot: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False, default="1.2")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    change_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
