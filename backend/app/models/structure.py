from typing import Optional

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin
from app.core.database import Base
from app.models._types import jsonb

# v2.0 受控节点类型（兼容期内允许 legacy 自由值）
STRUCTURE_NODE_TYPES = (
    "unit",        # 单位工程
    "branch",      # 分部工程
    "subbranch",   # 子分部工程
    "subitem",     # 分项工程
    "inspection",  # 检验批
    "building",    # 楼栋
    "floor",       # 楼层
    "zone",        # 施工区域/区段
    "part",        # 施工部位
)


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
    # v2.0：类型专属属性（如楼层标高、检验批容量、部位轴线），避免为每种类型加列
    attributes: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
