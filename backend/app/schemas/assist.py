"""v2.0 P6：AI 辅助（规则推导版）Schema。

统一约定：所有输出必须带 `source` 与 `basis`，表示结论从何而来。
本阶段不调用任何外部模型，`source` 恒为 "rules"。
"""
from typing import Optional

from pydantic import BaseModel, Field


class TemplateCandidate(BaseModel):
    template_code: str
    template_name: str
    score: int
    match_reason: str


class TemplateRecommendationItem(BaseModel):
    plan_item_id: Optional[str] = None
    category_code: str
    category_name: str
    current_template_code: str = ""
    candidates: list[TemplateCandidate] = Field(default_factory=list)
    note: str = ""


class TemplateRecommendationOut(BaseModel):
    source: str = "rules"
    project_id: str
    total: int
    items: list[TemplateRecommendationItem]


class ExplanationItem(BaseModel):
    rule_code: str
    document_id: Optional[str] = None
    document_title: Optional[str] = None
    category_code: Optional[str] = None
    location_name: Optional[str] = None
    explanation: str
    action: str
    basis: str


class ExplanationOut(BaseModel):
    source: str = "rules"
    project_id: str
    run_id: str
    rule_version: str
    total: int
    items: list[ExplanationItem]


class ClauseItem(BaseModel):
    code: str
    clause_no: str
    title: str
    content: str
    source_document: str
    source_url: str = ""
    version: str = ""


class ClauseQueryOut(BaseModel):
    source: str = "rules"
    disclaimer: str
    total: int
    items: list[ClauseItem]


class PortfolioProject(BaseModel):
    project_id: str
    name: str
    code: str
    status: str
    total: int
    done: int
    completion_rate: float
    overdue: int


class PortfolioOut(BaseModel):
    source: str = "rules"
    organization_id: str
    project_count: int
    total_items: int
    done_items: int
    completion_rate: float
    projects: list[PortfolioProject]


class AssistUsageOut(BaseModel):
    budgets: list[dict]
    usage: dict
