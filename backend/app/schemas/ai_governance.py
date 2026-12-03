"""v1.5 AI 治理 API 出入参。"""
from datetime import date, datetime
from typing import Literal, Optional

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
    # 单行缺失不在 schema 层拦截，由 import_clauses 逐行判为 rejected 并给出原因，
    # 避免一条脏数据导致整批 422。
    code: str = Field(default="", max_length=100)
    clause_no: str = Field(default="", max_length=60)
    title: str = Field(default="", max_length=255)
    content: str = ""
    source_document: str = Field(default="", max_length=255)
    source_url: str = Field(default="", max_length=500)
    version: str = Field(default="", max_length=60)
    # 日期用字符串接收，由服务层逐行解析；格式错误只影响该行，不整批 422。
    effective_date: str = Field(default="", max_length=32)


class ClauseImportIn(BaseModel):
    clauses: list[ClauseIn] = Field(min_length=1, max_length=500)
    dry_run: bool = False
    strict: bool = False
    overwrite: bool = True


class ClauseImportRowOut(BaseModel):
    index: int
    code: str
    clause_no: str
    version: str
    action: Literal["created", "updated", "skipped", "conflict", "rejected"]
    reason: str
    warnings: list[str] = Field(default_factory=list)


class ClauseImportReportOut(BaseModel):
    created: int
    updated: int
    skipped: int
    conflict: int
    rejected: int
    dry_run: bool
    rows: list[ClauseImportRowOut]
    note: str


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


class AiUsageItemOut(BaseModel):
    provider: str
    model: str
    status: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_micros: int


class AiUsageOut(BaseModel):
    items: list[AiUsageItemOut]
    total_calls: int
    total_input_tokens: int
    total_output_tokens: int
    total_cost_micros: int


class AiBudgetOut(BaseModel):
    scope_type: str
    scope_id: str
    period: str
    period_start: str
    limit_micros: int
    used_micros: int
    reserved_micros: int


class AiPriceIn(BaseModel):
    provider: str = Field(min_length=1, max_length=60)
    model: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=60)
    input_price_micros_per_1k: int = Field(ge=0)
    output_price_micros_per_1k: int = Field(ge=0)
    currency: str = Field(default="CNY", max_length=8)


class AiPriceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    provider: str
    model: str
    version: str
    input_price_micros_per_1k: int
    output_price_micros_per_1k: int
    currency: str
    effective_at: datetime
    is_active: bool
    created_at: datetime
