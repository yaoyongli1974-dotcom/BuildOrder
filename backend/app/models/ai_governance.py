"""v1.5 AI 治理：规范条文来源库（仅管理员导入经核实来源，系统不生成条文）。"""
from __future__ import annotations

from datetime import date

from sqlalchemy import Date, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin
from app.core.database import Base


class StandardClause(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "standard_clauses"
    __table_args__ = (
        UniqueConstraint("code", "clause_no", "version", name="uq_standard_clause_version"),
        Index("ix_standard_clause_code", "code", "clause_no"),
    )

    code: Mapped[str] = mapped_column(String(100), nullable=False)
    clause_no: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_document: Mapped[str] = mapped_column(String(255), nullable=False)
    source_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    version: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    imported_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")
