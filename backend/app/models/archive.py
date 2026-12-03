"""v2.0 P5：竣工资料组卷与移交。

归档锁定的是**资料版本**（`document_version_id`），不是资料当前状态：
资料在归档后仍可继续编辑，但已归档卷内的内容保持不变，可随时回溯。
"""
from sqlalchemy import (
    Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin
from app.core.database import Base
from app.models._types import jsonb

VOLUME_STATUSES = ("draft", "locked", "handed_over")
VOLUME_CATEGORIES = ("construction", "supervision", "acceptance", "completion", "other")


class ArchiveVolume(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "archive_volumes"
    __table_args__ = (
        UniqueConstraint("project_id", "volume_no", name="uq_archive_volume_no"),
        Index("ix_archive_volume_project_status", "project_id", "status"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False)
    volume_no: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="construction", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    handover_to: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    handover_at: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    handover_evidence: Mapped[dict] = mapped_column(jsonb(), default=dict)
    remark: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)


class ArchiveItem(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "archive_items"
    __table_args__ = (
        UniqueConstraint("volume_id", "document_id", "archive_code",
                         name="uq_archive_item_document_code"),
        Index("ix_archive_item_volume_order", "volume_id", "order_no"),
        Index("ix_archive_item_document", "document_id"),
        Index("ix_archive_item_catalog", "catalog_item_id"),
    )

    volume_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("archive_volumes.id", ondelete="CASCADE"), nullable=False)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="RESTRICT"), nullable=False)
    document_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_versions.id", ondelete="SET NULL"),
        nullable=True, default=None)
    order_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    archive_code: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    title_snapshot: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    version_snapshot: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    note: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    # 对应归档目录中的哪个条目（标准建议目录的显式关联）。
    # 为空表示"这份资料没有归到任何目录条目下"，缺项统计时会报出来。
    catalog_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("archive_catalog_items.id", ondelete="SET NULL"),
        nullable=True, default=None)
