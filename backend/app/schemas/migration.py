from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class MigrationPreviewIn(BaseModel):
    target_template_version_id: str
    mapping: dict = Field(default_factory=dict)


class MigrationRunIn(MigrationPreviewIn):
    expected_version: int = Field(ge=1)
    reason: str = Field(default="模板升级迁移", max_length=500)


class MigrationOut(ORMModel):
    id: str
    document_id: str
    source_template_version_id: str
    target_template_version_id: str
    source_data_version: int
    target_data_version: Optional[int] = None
    operator_id: str
    migration_mapping: dict
    migration_status: str
    validation_result: dict
    error_details: dict
    created_at: datetime
    completed_at: Optional[datetime] = None
