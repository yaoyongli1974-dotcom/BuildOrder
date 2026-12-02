"""v2.0 P2：施工工序与工序-资料规则 Schema。"""
from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

ProcessStatus = Literal["pending", "in_progress", "completed", "paused", "cancelled"]
DependencyType = Literal["finish_to_start", "start_to_start", "finish_to_finish"]
RuleTrigger = Literal["on_start", "on_finish", "on_inspection", "manual"]


class ProcessIn(BaseModel):
    code: str = Field(default="", max_length=50)
    name: str = Field(min_length=1, max_length=255)
    stage: str = Field(default="", max_length=50)
    process_type: str = Field(default="", max_length=50)
    structure_node_id: Optional[str] = None
    planned_start_date: Optional[date] = None
    planned_end_date: Optional[date] = None
    status: ProcessStatus = "pending"
    progress: int = Field(default=0, ge=0, le=100)
    responsible_user_id: Optional[str] = None
    sort_order: int = Field(default=0, ge=0, le=100000)
    description: str = ""
    attributes: dict = Field(default_factory=dict)


class ProcessPatch(BaseModel):
    code: Optional[str] = Field(default=None, max_length=50)
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    stage: Optional[str] = Field(default=None, max_length=50)
    process_type: Optional[str] = Field(default=None, max_length=50)
    structure_node_id: Optional[str] = None
    planned_start_date: Optional[date] = None
    planned_end_date: Optional[date] = None
    actual_start_date: Optional[date] = None
    actual_end_date: Optional[date] = None
    status: Optional[ProcessStatus] = None
    progress: Optional[int] = Field(default=None, ge=0, le=100)
    responsible_user_id: Optional[str] = None
    sort_order: Optional[int] = Field(default=None, ge=0, le=100000)
    description: Optional[str] = None
    attributes: Optional[dict] = None


class ProcessOut(ORMModel):
    id: str
    project_id: str
    code: str
    name: str
    stage: str
    process_type: str
    structure_node_id: Optional[str]
    planned_start_date: Optional[date]
    planned_end_date: Optional[date]
    actual_start_date: Optional[date]
    actual_end_date: Optional[date]
    status: str
    progress: int
    responsible_user_id: Optional[str]
    sort_order: int
    description: str
    attributes: dict = Field(default_factory=dict)
    created_at: datetime


class ProcessTransitionIn(BaseModel):
    """开始/完成工序：存在未完成前置工序时需 force + reason。"""

    force: bool = False
    reason: str = ""


class DependencyIn(BaseModel):
    depends_on_process_id: str
    dependency_type: DependencyType = "finish_to_start"
    lag_days: int = 0
    note: str = Field(default="", max_length=500)


class DependencyOut(ORMModel):
    id: str
    process_id: str
    depends_on_process_id: str
    dependency_type: str
    lag_days: int
    note: str


class RuleIn(BaseModel):
    process_id: Optional[str] = None
    trigger: RuleTrigger = "on_finish"
    category_code: str = Field(default="", max_length=100)
    template_code: str = Field(default="", max_length=100)
    required_qty: int = Field(default=1, ge=0)
    offset_days: int = 0
    condition: dict = Field(default_factory=dict)
    active: bool = True
    priority: int = 0
    description: str = ""
    standard_clause_refs: list[str] = Field(default_factory=list)


class RulePatch(BaseModel):
    process_id: Optional[str] = None
    trigger: Optional[RuleTrigger] = None
    category_code: Optional[str] = Field(default=None, max_length=100)
    template_code: Optional[str] = Field(default=None, max_length=100)
    required_qty: Optional[int] = Field(default=None, ge=0)
    offset_days: Optional[int] = None
    condition: Optional[dict] = None
    active: Optional[bool] = None
    priority: Optional[int] = None
    description: Optional[str] = None
    standard_clause_refs: Optional[list[str]] = None


class RuleOut(ORMModel):
    id: str
    project_id: str
    process_id: Optional[str]
    trigger: str
    category_code: str
    template_code: str
    required_qty: int
    offset_days: int
    condition: dict = Field(default_factory=dict)
    active: bool
    priority: int
    description: str
    standard_clause_refs: list[str] = Field(default_factory=list)
