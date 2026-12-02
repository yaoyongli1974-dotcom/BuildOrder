"""v1.5 AI 治理 API 出入参。"""
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class AiFieldOut(BaseModel):
    name: str
    label: str = ""
    required: bool = False
    default: str = ""
    current: bool = False


class AiContextOut(BaseModel):
    project_id: str
    document_id: str
    template_version_id: str
    context_hash: str
    project: dict
    fields: list[AiFieldOut]
    clauses: list[dict]


class AiIssueOut(BaseModel):
    field: str
    label: str = ""
    severity: str
    code: str
    message: str


class AiCheckOut(BaseModel):
    project_id: str
    document_id: str
    ok: bool
    counts: dict[str, int]
    issues: list[AiIssueOut]


class ClauseIn(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    clause_no: str = Field(default="", max_length=60)
    title: str = Field(default="", max_length=255)
    content: str = Field(min_length=1)
    source_document: str = Field(min_length=1, max_length=255)
    source_url: str = Field(default="", max_length=500)
    version: str = Field(min_length=1, max_length=60)
    effective_date: Optional[date] = None


class ClauseImportIn(BaseModel):
    clauses: list[ClauseIn] = Field(min_length=1, max_length=500)


class ClauseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    code: str
    clause_no: str
    title: str
    content: str
    source_document: str
    source_url: str
    version: str
    effective_date: Optional[date]
    checksum: str
    created_at: datetime
