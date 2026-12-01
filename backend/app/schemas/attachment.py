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
    created_at: datetime
