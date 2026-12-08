"""资料员模式：派生字段来源与人工覆盖标记。"""
from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin
from app.core.database import Base


class FormFieldOrigin(UUIDPkMixin, TimestampMixin, Base):
    """一行 = 某个填好的表里，一个派生字段来自哪张上游表。

    `overridden=True` 后，再次生成不会覆盖该字段；这保证人工修改不会被静默冲掉。
    """
    __tablename__ = "form_field_origins"
    __table_args__ = (
        UniqueConstraint("document_id", "field_key", name="uq_form_origin_document_field"),
    )

    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    field_key: Mapped[str] = mapped_column(String(120), nullable=False)
    source_form_code: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    source_document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    source_field: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    source_value: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    overridden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
