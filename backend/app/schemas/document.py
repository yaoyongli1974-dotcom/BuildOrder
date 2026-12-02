from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_id: Optional[str] = None
    code: str = Field(default="", max_length=100)
    sort_order: int = Field(default=0, ge=0, le=100000)
    # v2.0 P1 目录语义（可选，旧调用方不传时保持默认）
    catalog_node_code: str = Field(default="", max_length=100)
    required_qty: Optional[int] = Field(default=None, ge=0)
    default_template_code: str = Field(default="", max_length=120)
    standard_clause_refs: list[str] = Field(default_factory=list)


class CategoryOut(ORMModel):
    id: str
    project_id: str
    parent_id: Optional[str]
    name: str
    code: str
    sort_order: int
    catalog_node_code: str = ""
    required_qty: Optional[int] = None
    default_template_code: str = ""
    standard_clause_refs: list[str] = Field(default_factory=list)
    document_count: int = 0
    children: list["CategoryOut"] = Field(default_factory=list)


class DocumentCreate(BaseModel):
    category_id: Optional[str] = None
    template_version_id: str
    title: str = Field(min_length=1, max_length=255)
    code: str = Field(default="", max_length=100)
    structure_node_id: Optional[str] = None


class DocumentOut(ORMModel):
    id: str
    project_id: str
    category_id: Optional[str]
    template_id: str
    template_version_id: str
    structure_node_id: Optional[str]
    title: str
    code: str
    status: str
    version: int
    created_by: str
    updated_by: str
    created_at: datetime
    updated_at: datetime


class DocumentDetail(BaseModel):
    document: DocumentOut
    data: dict = Field(default_factory=dict)
    cells: dict = Field(default_factory=dict)
    computed: dict = Field(default_factory=dict)
    formulas: dict = Field(default_factory=dict)
    formula_results: dict = Field(default_factory=dict)
    formula_errors: dict = Field(default_factory=dict)
    template: dict = Field(default_factory=dict)
    project_info: dict = Field(default_factory=dict)


class DocumentSaveIn(BaseModel):
    version: int = Field(ge=1)
    data: dict
    cells: dict = Field(default_factory=dict)
    reason: str = Field(default="", max_length=500)
    change_summary: str = Field(default="", max_length=500)
    status: Optional[str] = Field(default=None, pattern="^(draft|editing|completed|archived)$")


class SaveResult(BaseModel):
    document: DocumentOut
    created_new_version: bool
    message: str = "保存成功"


class ValidationIssue(BaseModel):
    field: str
    message: str
    severity: str = "error"
    rule_id: str = ""
    rule_type: str = ""
    coordinate: Optional[str] = None
    row_index: Optional[int] = None
    column_index: Optional[int] = None
    actual_value: Optional[str] = None
    expected_value: Optional[str] = None
    validation_status: str = "failed"


class ValidateOut(BaseModel):
    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    error_count: int = 0
    warning_count: int = 0


class DocumentVersionOut(ORMModel):
    id: str
    document_id: str
    version: int
    data: dict
    cells: dict
    computed: dict
    formula_results: dict = Field(default_factory=dict)
    formula_errors: dict = Field(default_factory=dict)
    template_version_id: str
    reason: str
    change_summary: str
    created_by: str
    created_at: datetime


class CopyIn(BaseModel):
    target_project_id: Optional[str] = None
    target_category_id: Optional[str] = None
    title: Optional[str] = None


class MoveIn(BaseModel):
    category_id: Optional[str] = None
    structure_node_id: Optional[str] = None


class BatchIds(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=200)
    target_category_id: Optional[str] = None
    status: Optional[str] = None


class ImportPreview(BaseModel):
    sheets: list[dict]
    row_count: int
    col_count: int
    warnings: list[str] = Field(default_factory=list)


class ImportConfirm(BaseModel):
    project_id: str
    category_id: Optional[str] = None
    template_version_id: str
    title: str
    cells: dict
    merged_cells: list[dict] = Field(default_factory=list)
    rows: int
    cols: int


CategoryOut.model_rebuild()
