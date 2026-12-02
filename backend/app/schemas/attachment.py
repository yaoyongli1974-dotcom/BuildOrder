from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import ORMModel


class AttachmentOut(ORMModel):
    id: str
    document_id: str
    original_name: str
    content_type: str
    size: int
    checksum: str
    uploaded_by: str
    storage_backend: str = "local"
    storage_status: str = "active"
    verified_at: datetime | None = None
    verified_size: int | None = None
    created_at: datetime
