"""v2.0 P8：检验批条文参考数据（标准正文结构化，全局共享）。

一行 = 一个检验批里的一个检查项目（或允许偏差表的一个子行）。
本表只存标准原文的结构化结果，不绑定项目，也不代替现场验收记录。

约束：
- `row_key` 是自然键的哈希，用于幂等导入；
- `checksum` 是全部内容字段的哈希，用于判断是否需要更新；
- 导入按 `lot_id` 整批替换，避免标准修订后留下旧行。
"""
from sqlalchemy import Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin
from app.core.database import Base

CATEGORIES = ("主控项目", "一般项目", "未分类")
VERIFICATIONS = ("visual_verified_300dpi",)


class InspectionLotItem(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "inspection_lot_items"
    __table_args__ = (
        UniqueConstraint("standard_code", "row_key", name="uq_inspection_lot_row_key"),
        Index("ix_inspection_lot_standard", "standard_code", "standard_version"),
        Index("ix_inspection_lot_name", "lot_name"),
        Index("ix_inspection_lot_clause", "clause_no"),
    )

    standard_code: Mapped[str] = mapped_column(String(64), nullable=False)
    standard_version: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    division: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    subdivision: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    item_work: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    lot_id: Mapped[str] = mapped_column(String(300), nullable=False)
    lot_name: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)

    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    row_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    clause_no: Mapped[str] = mapped_column(String(32), nullable=False)
    item_name: Mapped[str] = mapped_column(String(500), nullable=False)
    quality_standard: Mapped[str] = mapped_column(Text, nullable=False, default="")
    inspection_method: Mapped[str] = mapped_column(Text, nullable=False, default="")
    inspection_quantity: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sub_item: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    allowed_deviation: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    source_page: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    verification: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    row_key: Mapped[str] = mapped_column(String(64), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="")
