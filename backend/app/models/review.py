from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb

REVIEW_STATES = {
    "submitted", "reviewing", "approved", "returned", "rejected", "withdrawn", "cancelled",
}
ACTIVE_REVIEW_STATES = {"submitted", "reviewing"}


class TemplateReview(UUIDPkMixin, TimestampMixin, Base):
    """模板审核流程实例。

    审核绑定精确的模板版本与内容快照 hash；模板内容或版本变化后旧审核自动失效。
    """
    __tablename__ = "template_reviews"
    __table_args__ = (
        Index("ix_template_review_template_state", "template_id", "state"),
        Index("ix_template_review_version", "template_version_id"),
        UniqueConstraint("template_id", "version_no", name="uq_template_review_version_no"),
        # 每个模板同时只允许一个进行中的审核（SQLite/PG 均支持部分唯一索引）。
        Index(
            "uq_template_review_active", "template_id", unique=True,
            postgresql_where=text("state IN ('submitted','reviewing')"),
            sqlite_where=text("state IN ('submitted','reviewing')"),
        ),
    )

    template_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("templates.id", ondelete="CASCADE"), nullable=False, index=True)
    template_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_versions.id", ondelete="CASCADE"), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="submitted", index=True)
    # 乐观锁：并发审批/巡检同时更新同一审核时，后提交者收到 StaleDataError → 409。
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="parallel")  # single|parallel|sequential
    required_approvals: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    flow_version: Mapped[str] = mapped_column(String(30), nullable=False, default="1.3")
    submitted_by: Mapped[str] = mapped_column(String(36), nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    decision_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    metadata_snapshot: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)

    __mapper_args__ = {"version_id_col": version}


class ReviewStep(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "review_steps"
    __table_args__ = (
        UniqueConstraint("review_id", "reviewer_id", name="uq_review_step_reviewer"),
        Index("ix_review_step_reviewer_status", "reviewer_id", "status"),
    )

    review_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    reviewer_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ReviewComment(UUIDPkMixin, Base):
    __tablename__ = "review_comments"
    __table_args__ = (Index("ix_review_comment_review_created", "review_id", "created_at"),)

    review_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("template_reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    step_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("review_steps.id", ondelete="SET NULL"), nullable=True)
    author_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"),
                                          nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
