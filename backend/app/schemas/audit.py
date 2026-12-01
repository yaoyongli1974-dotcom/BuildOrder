from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from app.schemas.common import ORMModel


class AuditLogOut(ORMModel):
    id: str
    actor_name: str
    action: str
    target_type: str
    target_id: str
    project_id: Optional[str]
    request_id: str
    result: str
    summary: dict
    created_at: datetime
