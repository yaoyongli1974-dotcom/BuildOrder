"""v2.0 P4：质量验收台账 Schema（检验批/材料/试验/验收）。"""
from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

InspectionConclusion = Literal["pending", "pass", "fail"]
RecheckResult = Literal["pending", "qualified", "unqualified"]
TestResult = Literal["pending", "qualified", "unqualified"]
AcceptanceType = Literal["self", "supervisor", "client", "archive"]
AcceptanceConclusion = Literal["pass", "fail", "conditional"]


class InspectionBatchIn(BaseModel):
    structure_node_id: str
    batch_no: str = Field(default="", max_length=64)
    subitem_code: str = Field(default="", max_length=64)
    quantity: Optional[float] = Field(default=None, ge=0)
    unit: str = Field(default="", max_length=16)
    inspection_date: Optional[date] = None
    remark: str = Field(default="", max_length=1000)
    source_document_id: Optional[str] = None
    inspection_lot_item_id: Optional[str] = None


class InspectionBatchPatch(BaseModel):
    structure_node_id: Optional[str] = None
    batch_no: Optional[str] = Field(default=None, max_length=64)
    subitem_code: Optional[str] = Field(default=None, max_length=64)
    quantity: Optional[float] = Field(default=None, ge=0)
    unit: Optional[str] = Field(default=None, max_length=16)
    inspection_date: Optional[date] = None
    remark: Optional[str] = Field(default=None, max_length=1000)
    source_document_id: Optional[str] = None
    inspection_lot_item_id: Optional[str] = None


class InspectionConcludeIn(BaseModel):
    conclusion: Literal["pass", "fail"]
    remark: str = Field(default="", max_length=1000)


class InspectionBatchOut(ORMModel):
    id: str
    project_id: str
    structure_node_id: str
    subitem_code: str
    batch_no: str
    quantity: Optional[float]
    unit: str
    inspection_date: Optional[date]
    conclusion: str
    conclusion_by: Optional[str]
    concluded_at: Optional[datetime]
    source_document_id: Optional[str]
    inspection_lot_item_id: Optional[str] = None
    remark: str
    created_at: datetime


class InspectionLotCoverageItemOut(BaseModel):
    lot_id: str
    lot_name: str
    division: str
    subdivision: str
    item_work: str
    total: int
    batch_id: Optional[str] = None
    batch_no: Optional[str] = None
    conclusion: Optional[str] = None


class InspectionLotCoverageOut(BaseModel):
    standard_code: str
    standard_version: str
    total: int
    covered: int
    missing: int
    items: list[InspectionLotCoverageItemOut]


class MaterialIn(BaseModel):
    material_name: str = Field(min_length=1, max_length=255)
    material_code: str = Field(default="", max_length=64)
    batch_no: str = Field(default="", max_length=64)
    supplier: str = Field(default="", max_length=255)
    certificate_no: str = Field(default="", max_length=64)
    arrival_date: Optional[date] = None
    recheck_required: bool = False
    recheck_result: RecheckResult = "pending"
    structure_node_id: Optional[str] = None
    source_document_id: Optional[str] = None
    remark: str = Field(default="", max_length=1000)


class MaterialPatch(BaseModel):
    material_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    material_code: Optional[str] = Field(default=None, max_length=64)
    batch_no: Optional[str] = Field(default=None, max_length=64)
    supplier: Optional[str] = Field(default=None, max_length=255)
    certificate_no: Optional[str] = Field(default=None, max_length=64)
    arrival_date: Optional[date] = None
    recheck_required: Optional[bool] = None
    recheck_result: Optional[RecheckResult] = None
    structure_node_id: Optional[str] = None
    source_document_id: Optional[str] = None
    remark: Optional[str] = Field(default=None, max_length=1000)


class MaterialOut(ORMModel):
    id: str
    project_id: str
    material_code: str
    material_name: str
    batch_no: str
    supplier: str
    certificate_no: str
    arrival_date: Optional[date]
    recheck_required: bool
    recheck_result: str
    structure_node_id: Optional[str]
    source_document_id: Optional[str]
    remark: str
    created_at: datetime


class TestIn(BaseModel):
    test_type: str = Field(min_length=1, max_length=64)
    specimen_no: str = Field(default="", max_length=64)
    commissioned_at: Optional[date] = None
    reported_at: Optional[date] = None
    result: TestResult = "pending"
    lab_name: str = Field(default="", max_length=255)
    structure_node_id: Optional[str] = None
    material_record_id: Optional[str] = None
    source_document_id: Optional[str] = None
    remark: str = Field(default="", max_length=1000)


class TestPatch(BaseModel):
    test_type: Optional[str] = Field(default=None, min_length=1, max_length=64)
    specimen_no: Optional[str] = Field(default=None, max_length=64)
    commissioned_at: Optional[date] = None
    reported_at: Optional[date] = None
    result: Optional[TestResult] = None
    lab_name: Optional[str] = Field(default=None, max_length=255)
    structure_node_id: Optional[str] = None
    material_record_id: Optional[str] = None
    source_document_id: Optional[str] = None
    remark: Optional[str] = Field(default=None, max_length=1000)


class TestOut(ORMModel):
    id: str
    project_id: str
    test_type: str
    specimen_no: str
    commissioned_at: Optional[date]
    reported_at: Optional[date]
    result: str
    lab_name: str
    structure_node_id: Optional[str]
    material_record_id: Optional[str]
    source_document_id: Optional[str]
    remark: str
    created_at: datetime


class AcceptanceIn(BaseModel):
    inspection_batch_id: str
    acceptance_type: AcceptanceType
    conclusion: AcceptanceConclusion
    source_document_id: Optional[str] = None
    remark: str = Field(default="", max_length=1000)


class AcceptanceOut(ORMModel):
    id: str
    project_id: str
    inspection_batch_id: str
    acceptance_type: str
    conclusion: str
    accepted_by: Optional[str]
    accepted_at: Optional[datetime]
    source_document_id: Optional[str]
    remark: str
    created_at: datetime
