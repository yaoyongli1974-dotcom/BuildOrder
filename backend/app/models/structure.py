from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin
from app.core.database import Base


class StructureNode(UUIDPkMixin, TimestampMixin, Base):
    """通用工程结构树节点。type 为可扩展字符串，不硬编码层级。"""

    __tablename__ = "project_structure_nodes"
    __table_args__ = (
        Index("ix_structure_project_parent", "project_id", "parent_id"),
        Index("ix_structure_project_type", "project_id", "node_type"),
    )

    project_id: Mapped[str] = mapped_column(String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("project_structure_nodes.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    node_type: Mapped[str] = mapped_column(String(50), nullable=False, default="unit")  # unit/branch/subitem/inspection/...
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    remark: Mapped[str] = mapped_column(String(500), nullable=False, default="")
