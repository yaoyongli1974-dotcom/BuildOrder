from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from app.schemas.common import ORMModel


class ExportOut(ORMModel):
    id: str
    project_id: str
    document_id: Optional[str]
    export_type: str
    status: str
    file_name: str
    error: str
    created_at: datetime
    finished_at: Optional[datetime]
