"""v2.0 P7：归档目录条目（标准目录参考数据）。

与 `archive_volumes` / `archive_items` 的区别：
- 本表是**标准给出的建议目录**（如 JGJ/T 185-2009 附录 A），全局共享、不绑定项目；
- 组卷时按项目从本表挑选条目，落成 `archive_items` 的实际资料。

保存去向用状态枚举而不是符号字形：
`archive`（● 归档保存）、`process`（○ 过程保存，是否归档自行确定）、
`none`（空白）、`unknown`（扫描件跨页裁切无法确认）。
"""
from sqlalchemy import Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin
from app.core.database import Base

SAVE_STATES = ("archive", "process", "none", "unknown")


class ArchiveCatalogItem(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "archive_catalog_items"
    __table_args__ = (
        UniqueConstraint("catalog_code", "catalog_version", "item_no",
                         name="uq_archive_catalog_item_no"),
        Index("ix_archive_catalog_code_category",
              "catalog_code", "catalog_version", "category_code"),
        Index("ix_archive_catalog_name", "name"),
    )

    catalog_code: Mapped[str] = mapped_column(String(64), nullable=False)
    catalog_version: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    item_no: Mapped[int] = mapped_column(Integer, nullable=False)
    page_no: Mapped[int] = mapped_column(Integer, nullable=True, default=None)

    category_code: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    category_name: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    group_title: Mapped[str] = mapped_column(String(100), nullable=False, default="")

    name: Mapped[str] = mapped_column(String(500), nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    construction_state: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    supervision_state: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    owner_state: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    archive_state: Mapped[str] = mapped_column(String(16), nullable=False, default="none")

    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="")
