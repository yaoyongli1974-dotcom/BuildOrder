from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class TemplateCreate(BaseModel):
    template_code: str = Field(min_length=1, max_length=100)
    template_name: str = Field(min_length=1, max_length=255)
    category: str = Field(default="", max_length=100)
    professional_type: str = Field(default="", max_length=100)
    applicable_region: str = Field(default="", max_length=100)
    standard_reference: str = Field(default="", max_length=255)
    source_note: str = Field(default="", max_length=2000)
    description: str = Field(default="", max_length=2000)
    document_type: str = Field(default="", max_length=100)
    project_type: str = Field(default="", max_length=100)
    standard_code: str = Field(default="", max_length=100)
    standard_name: str = Field(default="", max_length=255)
    standard_version: str = Field(default="", max_length=100)
    standard_effective_date: Optional[date] = None
    standard_expiry_date: Optional[date] = None
    keywords: str = Field(default="", max_length=2000)
    applicable_scope: str = Field(default="", max_length=2000)
    visibility: str = Field(default="public", pattern="^(public|private)$")
    tags: str = Field(default="", max_length=1000)
    stages: str = Field(default="", max_length=200)
    document_category: str = Field(default="", max_length=100)
    usage_notes: str = Field(default="", max_length=4000)
    field_schema: dict
    table_layout: dict
    validation_rules: dict = Field(default_factory=dict)
    print_config: dict = Field(default_factory=dict)
    formulas: dict = Field(default_factory=dict)
    publish: bool = Field(default=True)


class VersionCreate(BaseModel):
    field_schema: dict
    table_layout: dict
    validation_rules: dict = Field(default_factory=dict)
    print_config: dict = Field(default_factory=dict)
    formulas: dict = Field(default_factory=dict)
    change_summary: str = Field(default="", max_length=500)
    publish: bool = Field(default=True)


class TemplateStatusIn(BaseModel):
    status: str = Field(pattern="^(draft|review|published|deprecated|disabled)$")
    reason: str = Field(default="", max_length=1000)
    version_id: Optional[str] = None


class TemplateMetadataIn(BaseModel):
    category: Optional[str] = Field(default=None, max_length=100)
    professional_type: Optional[str] = Field(default=None, max_length=100)
    applicable_region: Optional[str] = Field(default=None, max_length=100)
    document_type: Optional[str] = Field(default=None, max_length=100)
    project_type: Optional[str] = Field(default=None, max_length=100)
    tags: Optional[str] = Field(default=None, max_length=1000)
    stages: Optional[str] = Field(default=None, max_length=200)
    document_category: Optional[str] = Field(default=None, max_length=100)
    usage_notes: Optional[str] = Field(default=None, max_length=4000)
    description: Optional[str] = Field(default=None, max_length=2000)


class TemplateOut(ORMModel):
    id: str
    template_code: str
    template_name: str
    category: str
    professional_type: str
    applicable_region: str
    standard_reference: str
    current_version: int
    status: str
    source_note: str
    description: str
    document_type: str = ""
    project_type: str = ""
    standard_code: str = ""
    standard_name: str = ""
    standard_version: str = ""
    standard_effective_date: Optional[date] = None
    standard_expiry_date: Optional[date] = None
    keywords: str = ""
    applicable_scope: str = ""
    visibility: str = "public"
    tags: str = ""
    stages: str = ""
    document_category: str = ""
    usage_notes: str = ""
    status_reason: str = ""
    status_changed_at: Optional[datetime] = None
    status_changed_by: Optional[str] = None
    review_state: str = "none"
    review_version_id: Optional[str] = None
    approved_review_id: Optional[str] = None
    approved_content_hash: str = ""
    created_by: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class TemplateVersionOut(ORMModel):
    id: str
    template_id: str
    version: int
    field_schema: dict
    table_layout: dict
    validation_rules: dict
    print_config: dict
    formulas: dict = Field(default_factory=dict)
    metadata_snapshot: dict = Field(default_factory=dict)
    schema_version: str = "1.2"
    status: str
    change_summary: str
    created_at: datetime
    published_at: Optional[datetime] = None


class ValidationResult(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
