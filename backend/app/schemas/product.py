from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class PlanIn(BaseModel):
    code: str = Field(min_length=1, max_length=40, pattern="^[a-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    price_cents: int = Field(default=0, ge=0)
    currency: str = Field(default="CNY", max_length=8)
    billing_period: str = Field(default="month", max_length=20)
    trial_days: int = Field(default=0, ge=0, le=365)
    features: dict = Field(default_factory=dict)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=0, le=10000)


class PlanOut(ORMModel):
    id: str
    code: str
    name: str
    description: str
    price_cents: int
    currency: str
    billing_period: str
    trial_days: int
    features: dict
    is_active: bool
    sort_order: int


class SubscribeIn(BaseModel):
    plan_code: str = Field(min_length=1, max_length=40)
    organization_id: Optional[str] = None


class SubscriptionOut(ORMModel):
    id: str
    organization_id: Optional[str]
    user_id: Optional[str]
    plan_code: str
    status: str
    trial_ends_at: Optional[datetime]
    period_start: Optional[datetime]
    period_end: Optional[datetime]
    cancel_at_period_end: bool
    created_at: datetime


class EntitlementItem(BaseModel):
    key: str
    label: str
    enabled: bool
    limit: Optional[int] = None
    used: Optional[int] = None
    unit: str = ""


class EntitlementsOut(BaseModel):
    plan_code: str
    plan_name: str
    status: str
    trial_ends_at: Optional[datetime] = None
    scope: str = "user"
    items: list[EntitlementItem] = Field(default_factory=list)
    features: dict = Field(default_factory=dict)


class UsageOut(BaseModel):
    scope: str
    organization_id: Optional[str] = None
    plan_code: str
    status: str
    metrics: dict = Field(default_factory=dict)


class CatalogIn(BaseModel):
    code: str = Field(min_length=1, max_length=100, pattern="^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=255)
    engineering_type: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=2000)
    items: list[dict] = Field(default_factory=list)
    region_code: str = Field(default="", max_length=12)
    professional_category: str = Field(default="", max_length=50)
    standard_id: Optional[str] = None


class CatalogOut(ORMModel):
    id: str
    code: str
    name: str
    version: int
    engineering_type: str
    description: str
    items: list
    status: str
    created_by: str
    published_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    latest_version: int = 1
    region_code: str = ""
    professional_category: str = ""
    standard_id: Optional[str] = None


class CatalogApplyIn(BaseModel):
    catalog_id: str
    mode: str = Field(default="merge", pattern="^(merge|preview)$")


class ProjectCatalogOut(ORMModel):
    id: str
    project_id: str
    catalog_id: str
    catalog_code: str
    catalog_version: int
    snapshot: list
    applied_by: str
    created_at: datetime


class WorkbenchCategory(BaseModel):
    id: str
    name: str
    code: str
    parent_id: Optional[str] = None
    total: int = 0
    completed: int = 0
    pending: int = 0
    completion_rate: float = 0.0


class WorkbenchTodo(BaseModel):
    document_id: str
    title: str
    status: str
    updated_at: datetime
    reason: str = ""


class WorkbenchOut(BaseModel):
    project_id: str
    name: str
    code: str
    status: str
    stage: str
    project_type: str
    basic_info: dict
    units: dict
    totals: dict
    status_counts: dict
    completion_rate: float
    categories: list[WorkbenchCategory]
    members: list[dict]
    todos: list[WorkbenchTodo]
    recent_activity: list[dict]
    quality: dict
    catalog: Optional[dict] = None


class QualityCheckIn(BaseModel):
    document_ids: Optional[list[str]] = Field(default=None, max_length=500)
    category_id: Optional[str] = None


class QualityIssueOut(ORMModel):
    id: str
    run_id: str
    project_id: str
    document_id: Optional[str]
    document_title: str
    severity: str
    rule_code: str
    rule_name: str
    field: str
    message: str
    suggestion: str
    rule_version: str
    status: str
    resolved_by: Optional[str]
    resolved_at: Optional[datetime]
    created_at: datetime


class QualityRunOut(ORMModel):
    id: str
    project_id: str
    document_id: Optional[str]
    scope: str
    status: str
    rule_version: str
    error_count: int
    warning_count: int
    info_count: int
    checked_count: int
    summary: dict
    created_by: str
    finished_at: Optional[datetime]
    created_at: datetime


class QualityResultOut(BaseModel):
    run: QualityRunOut
    issues: list[QualityIssueOut] = Field(default_factory=list)


class GenerationJobIn(BaseModel):
    template_version_id: str
    category_id: Optional[str] = None
    structure_node_id: Optional[str] = None
    count: int = Field(default=1, ge=1, le=200)
    title_prefix: str = Field(default="", max_length=120)
    title_start: int = Field(default=1, ge=1, le=100000)
    common_data: dict = Field(default_factory=dict)
    copy_from_document_id: Optional[str] = None
    idempotency_key: Optional[str] = Field(default=None, max_length=120)


class GenerationItemOut(ORMModel):
    id: str
    job_id: str
    document_id: Optional[str]
    title: str
    status: str
    error_code: str
    error_message: str
    attempt_count: int
    result: dict
    created_at: datetime


class GenerationJobOut(ORMModel):
    id: str
    project_id: str
    template_version_id: str
    category_id: Optional[str]
    status: str
    idempotency_key: Optional[str]
    options: dict
    total_count: int
    succeeded_count: int
    failed_count: int
    skipped_count: int
    progress: int
    error: str
    created_by: str
    created_at: datetime
    started_at: Optional[datetime]
    finished_at: Optional[datetime]


class GenerationJobDetail(BaseModel):
    job: GenerationJobOut
    items: list[GenerationItemOut] = Field(default_factory=list)


class ExportBatchIn(BaseModel):
    export_format: str = Field(default="pdf", pattern="^(pdf|xlsx)$")
    document_ids: Optional[list[str]] = Field(default=None, max_length=500)
    category_id: Optional[str] = None
    status: Optional[str] = Field(default=None, pattern="^(draft|editing|completed|archived)$")


class ExportBatchOut(ORMModel):
    id: str
    project_id: str
    export_format: str
    scope: dict
    status: str
    total_count: int
    succeeded_count: int
    failed_count: int
    file_name: str
    file_size: int
    manifest: dict
    error: str
    created_by: str
    created_at: datetime
    started_at: Optional[datetime]
    finished_at: Optional[datetime]


class OnboardingStepIn(BaseModel):
    step: str = Field(min_length=1, max_length=40)
    completed: bool = True
    organization_id: Optional[str] = None


class OnboardingOut(BaseModel):
    steps: list[dict]
    current_step: str
    completed: bool
    completion_rate: float


class AiSuggestIn(BaseModel):
    fields: Optional[list[str]] = None
    request_id: Optional[str] = Field(default=None, max_length=100)


class AiSuggestionOut(ORMModel):
    id: str
    project_id: str
    document_id: str
    field: str
    suggestion: str
    rationale: str
    source: str
    provider: str
    status: str
    requested_by: str
    decided_by: Optional[str]
    decided_at: Optional[datetime]
    applied_version: Optional[int]
    original_value: str = ""
    decision_reason: str = ""
    source_ref: dict = Field(default_factory=dict)
    model_version: str = ""
    context_hash: str = ""
    confidence: float = 0.0
    created_at: datetime


class AiDecisionIn(BaseModel):
    value: Optional[str] = None
    reason: str = Field(default="", max_length=500)
