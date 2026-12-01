from datetime import datetime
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
    field_schema: dict
    table_layout: dict
    validation_rules: dict = Field(default_factory=dict)
    print_config: dict = Field(default_factory=dict)
    publish: bool = Field(default=True)


class VersionCreate(BaseModel):
    field_schema: dict
    table_layout: dict
    validation_rules: dict = Field(default_factory=dict)
    print_config: dict = Field(default_factory=dict)
    change_summary: str = Field(default="", max_length=500)
    publish: bool = Field(default=True)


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
    status: str
    change_summary: str
    created_at: datetime


class ValidationResult(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
