from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb


class Project(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "projects"

    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    # 工程基本信息：结构化存储，关键字段同时保留为列便于检索
    basic_info: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    build_unit: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    construction_unit: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    supervision_unit: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    design_unit: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    survey_unit: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    address: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    project_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    structure_type: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    building_area: Mapped[Optional[float]] = mapped_column(nullable=True)
    floors: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    start_date: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    planned_end_date: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    project_manager: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    # v2.0：地区/专业/标准包绑定（可空，兼容历史工程）
    region_code: Mapped[str] = mapped_column(String(12), nullable=False, default="", index=True)
    professional_category: Mapped[str] = mapped_column(String(50), nullable=False, default="", index=True)
    standard_set_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("standard_sets.id", ondelete="SET NULL"), nullable=True, index=True)
    remarks: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)  # active | archived
    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    organization_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    archived_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class ProjectMember(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_project_user"),)

    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(30), nullable=False, default="viewer", index=True)  # owner | reviewer | editor | viewer
    permissions: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    added_by: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)


class ProjectUnit(UUIDPkMixin, TimestampMixin, Base):
    """单位工程（兼容表）；通用结构树亦可将 unit 作为根节点。"""

    __tablename__ = "project_units"
    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
