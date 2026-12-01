from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import UUIDPkMixin, utcnow
from app.core.database import Base


class ExportJob(UUIDPkMixin, Base):
    __tablename__ = "export_jobs"

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    batch_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    export_type: Mapped[str] = mapped_column(String(20), nullable=False)  # xlsx | pdf
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="done", index=True)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
