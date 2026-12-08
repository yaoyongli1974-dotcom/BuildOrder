"""v2.0 P8：检验批参考数据 Schema。"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class InspectionLotItemIn(BaseModel):
    # 逐行判定 rejected，单行脏数据不导致整批 422。
    standard_code: str = Field(default="", max_length=64)
    standard_version: str = Field(default="", max_length=60)
    division: str = Field(default="", max_length=100)
    subdivision: str = Field(default="", max_length=100)
    item_work: str = Field(default="", max_length=200)
    lot_id: str = Field(default="", max_length=300)
    lot_name: str = Field(default="", max_length=200)
    category: str = Field(default="", max_length=20)
    seq: int = 0
    row_no: int = 0
    clause_no: str = Field(default="", max_length=32)
    item_name: str = Field(default="", max_length=500)
    quality_standard: str = ""
    inspection_method: str = ""
    inspection_quantity: str = ""
    sub_item: str = Field(default="", max_length=500)
    allowed_deviation: str = Field(default="", max_length=255)
    source_page: str = Field(default="", max_length=60)
    verification: str = Field(default="", max_length=40)
    note: str = ""


class InspectionLotImportIn(BaseModel):
    items: list[InspectionLotItemIn] = Field(min_length=1, max_length=5000)
    dry_run: bool = False
    replace_lots: bool = True


class InspectionLotImportRowOut(BaseModel):
    index: int
    lot_id: str
    clause_no: str
    item_name: str
    action: Literal["created", "updated", "skipped", "conflict", "rejected"]
    reason: str = ""


class InspectionLotImportReportOut(BaseModel):
    created: int
    updated: int
    skipped: int
    conflict: int
    rejected: int
    deleted: int
    dry_run: bool
    rows: list[InspectionLotImportRowOut]


class InspectionLotItemOut(ORMModel):
    id: str
    standard_code: str
    standard_version: str
    division: str
    subdivision: str
    item_work: str
    lot_id: str
    lot_name: str
    category: str
    seq: int
    row_no: int
    clause_no: str
    item_name: str
    quality_standard: str
    inspection_method: str
    inspection_quantity: str
    sub_item: str
    allowed_deviation: str
    source_page: str
    verification: str
    note: str


class InspectionLotListOut(BaseModel):
    total: int
    items: list[InspectionLotItemOut]


class InspectionLotLotOut(BaseModel):
    standard_code: str
    standard_version: str
    lot_id: str
    lot_name: str
    division: str
    subdivision: str
    item_work: str
    total: int


class InspectionLotStandardOut(BaseModel):
    standard_code: str
    standard_version: str
    total: int
    lots: int
