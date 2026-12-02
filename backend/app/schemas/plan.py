"""v2.0 P2：资料计划与计划项 Schema。"""
from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

PlanStatus = Literal["draft", "active", "archived"]
PlanItemStatus = Literal[
    "pending", "in_progress", "submitted", "approved", "waived", "not_applicable",
]
PlanItemSource = Literal["catalog", "process", "manual"]
PlanMode = Literal["preview", "commit"]


class PlanScope(BaseModel):
    """生成范围：默认展开全部部位节点与全部含 required_qty 的目录。"""

    node_ids: list[str] = Field(default_factory=list)
    category_codes: list[str] = Field(default_factory=list)
    include_process_rules: bool = True


class PlanGenerateIn(BaseModel):
    standard_set_id: Optional[str] = None
    catalog_id: Optional[str] = None
    mode: PlanMode = "preview"
    code: str = Field(default="PLAN", max_length=50)
    scope: PlanScope = Field(default_factory=PlanScope)
    due_date: Optional[date] = None


class PlanItemPreview(BaseModel):
    category_code: str
    category_name: str
    structure_node_id: Optional[str]
    location_name: str
    template_code: str
    required_qty: int
    source: PlanItemSource
    process_id: Optional[str] = None
    rule_id: Optional[str] = None
    sort_order: int = 0


class PlanGenerateOut(BaseModel):
    mode: PlanMode
    standard_set_id: Optional[str]
    catalog_id: Optional[str]
    total: int
    created: int = 0
    skipped: int = 0
    plan_id: Optional[str] = None
    version: Optional[int] = None
    by_source: dict[str, int] = Field(default_factory=dict)
    items: list[PlanItemPreview] = Field(default_factory=list)


class PlanOut(ORMModel):
    id: str
    project_id: str
    standard_set_id: Optional[str]
    catalog_id: Optional[str]
    code: str
    version: int
    status: str
    summary: dict = Field(default_factory=dict)
    generated_by: Optional[str]
    generated_at: datetime
    created_at: datetime


class PlanItemOut(ORMModel):
    id: str
    plan_id: str
    project_id: str
    category_id: Optional[str]
    category_code: str
    category_name: str
    structure_node_id: Optional[str]
    location_key: str = ""
    location_name: str
    process_id: Optional[str]
    rule_id: Optional[str]
    template_code: str
    required_qty: int
    status: str
    source: str
    due_date: Optional[date]
    owner_id: Optional[str]
    document_id: Optional[str]
    waiver_reason: str
    sort_order: int
    attributes: dict = Field(default_factory=dict)
    created_at: datetime


class PlanItemPatch(BaseModel):
    status: Optional[PlanItemStatus] = None
    due_date: Optional[date] = None
    owner_id: Optional[str] = None
    required_qty: Optional[int] = Field(default=None, ge=0)
    template_code: Optional[str] = Field(default=None, max_length=100)
    document_id: Optional[str] = None
    # 变更原因：修改计划必须留痕
    reason: str = Field(min_length=1, max_length=500)


class PlanWaiveIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class PlanSummaryOut(BaseModel):
    plan_id: str
    total: int
    by_status: dict[str, int] = Field(default_factory=dict)
    by_source: dict[str, int] = Field(default_factory=dict)
    by_owner: dict[str, int] = Field(default_factory=dict)
    completion_rate: float = 0.0
    overdue: int = 0


class ChangeLogOut(ORMModel):
    id: str
    plan_id: str
    item_id: Optional[str]
    action: str
    reason: str
    before: dict = Field(default_factory=dict)
    after: dict = Field(default_factory=dict)
    actor_id: Optional[str]
    created_at: datetime


class TaskOut(BaseModel):
    """跨项目「我的任务」视图。"""

    item_id: str
    plan_id: str
    project_id: str
    project_name: str
    category_code: str
    category_name: str
    location_name: str
    template_code: str
    status: str
    source: str
    due_date: Optional[date]
    required_qty: int
    overdue: bool = False


class PlanItemDocumentIn(BaseModel):
    """由计划项生成资料：可显式指定模板版本，否则按计划项模板编码取当前发布版本。"""

    template_version_id: Optional[str] = None
    title: Optional[str] = Field(default=None, max_length=255)


class PlanItemDocumentOut(BaseModel):
    plan_id: str
    item_id: str
    document_id: str
    title: str
    status: str
    document_status: str
