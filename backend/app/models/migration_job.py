from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import TimestampMixin, UUIDPkMixin, utcnow
from app.core.database import Base
from app.models._types import jsonb

JOB_STATES = {"queued", "running", "completed", "partial_failed", "failed", "cancelled"}
ITEM_STATES = {"pending", "running", "succeeded", "failed", "skipped", "conflict", "cancelled"}


class MigrationJob(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "migration_jobs"
    __table_args__ = (
        Index("ix_migration_job_project_status", "project_id", "status"),
        Index("ix_migration_job_status_heartbeat", "status", "heartbeat_at"),
    )

    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    target_template_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    mapping: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), unique=True, nullable=True)
    total_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    succeeded_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    conflict_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancelled_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=1800)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    result_summary: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class MigrationJobItem(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "migration_job_items"
    __table_args__ = (
        UniqueConstraint("job_id", "document_id", name="uq_migration_job_document"),
        Index("ix_migration_item_job_status", "job_id", "status"),
    )

    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("migration_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    document_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    result: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class StorageIntegrityReport(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "storage_integrity_reports"

    project_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    scope: Mapped[str] = mapped_column(String(30), nullable=False, default="project")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="completed", index=True)
    checked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    orphan_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    size_mismatch_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hash_mismatch_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    details: Mapped[dict] = mapped_column(jsonb(), nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False, default="")
