"""v2.0 P1：地区/专业标准与标准包领域模型。

设计要点：
- 标准是「可核实的事实」，不是模板；模板通过 `templates.standard_id` 反向关联。
- 标准内容按版本不可变发布；`verification_state` 显式区分「已核实/未核实/存在争议」，
  未核实标准可入库但不得作为合规依据对外宣称。
- 标准包（StandardSet）是「某地区 + 某专业 + 某工程类型」适用的标准集合，
  工程通过 `projects.standard_set_id` 绑定，用于后续资料计划生成。
"""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base

# 受控枚举：标准类别
STANDARD_CATEGORIES = ("national", "industry", "local", "group", "enterprise")
# 受控枚举：核实状态（unverified 必须在 UI 显式提示）
VERIFICATION_STATES = ("unverified", "verified", "disputed")
# 受控枚举：标准生命周期
STANDARD_STATUSES = ("draft", "active", "superseded", "withdrawn")
# 受控枚举：标准包状态
STANDARD_SET_STATUSES = ("draft", "published", "archived")


class Standard(UUIDPkMixin, TimestampMixin, Base):
    """标准主数据（如 DB 61/T 5121-2025《建筑工程资料管理规程》）。"""

    __tablename__ = "standards"
    __table_args__ = (
        UniqueConstraint("code", name="uq_standard_code"),
        Index("ix_standard_region_professional", "region_code", "professional"),
    )

    code: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="local", index=True)
    issuer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    region_code: Mapped[str] = mapped_column(String(12), nullable=False, default="", index=True)
    professional: Mapped[str] = mapped_column(String(50), nullable=False, default="", index=True)
    engineering_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    publication_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    effective_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    # 核实：未取得官方原文的标准必须保持 unverified
    verification_state: Mapped[str] = mapped_column(
        String(20), nullable=False, default="unverified", index=True)
    verification_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    scope_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")


class StandardVersion(UUIDPkMixin, TimestampMixin, Base):
    """标准版本快照：内容不可变，发布需记录日期与校验和。"""

    __tablename__ = "standard_versions"
    __table_args__ = (
        UniqueConstraint("standard_id", "version_label", name="uq_standard_version_label"),
        Index("ix_standard_version_status", "standard_id", "status"),
    )

    standard_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("standards.id", ondelete="CASCADE"), nullable=False, index=True)
    version_label: Mapped[str] = mapped_column(String(60), nullable=False)
    effective_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    published_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class StandardApplicability(UUIDPkMixin, TimestampMixin, Base):
    """标准的适用范围：工程类型 × 专业，避免用一段自由文本表达适用性。"""

    __tablename__ = "standard_applicability"
    __table_args__ = (
        UniqueConstraint("standard_id", "engineering_type", "professional",
                         name="uq_standard_applicability"),
    )

    standard_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("standards.id", ondelete="CASCADE"), nullable=False, index=True)
    engineering_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    professional: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class StandardSet(UUIDPkMixin, TimestampMixin, Base):
    """标准包：某地区/专业/工程类型下「应当执行」的标准集合，工程计划的依据。"""

    __tablename__ = "standard_sets"
    __table_args__ = (
        UniqueConstraint("code", "version", name="uq_standard_set_code_version"),
        Index("ix_standard_set_region", "region_code", "professional", "status"),
    )

    code: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    region_code: Mapped[str] = mapped_column(String(12), nullable=False, default="", index=True)
    professional: Mapped[str] = mapped_column(String(50), nullable=False, default="", index=True)
    engineering_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")


class StandardSetMember(UUIDPkMixin, TimestampMixin, Base):
    """标准包成员：引用标准主数据，或仅登记标准编号（未入库时的待核实占位）。"""

    __tablename__ = "standard_set_members"
    __table_args__ = (
        UniqueConstraint("set_id", "standard_code", name="uq_standard_set_member_code"),
        Index("ix_standard_set_member_set", "set_id", "sort_order"),
    )

    set_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("standard_sets.id", ondelete="CASCADE"), nullable=False, index=True)
    standard_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("standards.id", ondelete="SET NULL"), nullable=True)
    standard_code: Mapped[str] = mapped_column(String(120), nullable=False)
    standard_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
