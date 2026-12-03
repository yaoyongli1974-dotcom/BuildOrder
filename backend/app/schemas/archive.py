"""v2.0 P5：资料台账与竣工组卷 Schema。"""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

VolumeStatus = Literal["draft", "locked", "handed_over"]
VolumeCategory = Literal["construction", "supervision", "acceptance", "completion", "other"]


class VolumeIn(BaseModel):
    volume_no: str = Field(default="", max_length=64)
    title: str = Field(min_length=1, max_length=255)
    category: VolumeCategory = "construction"
    remark: str = Field(default="", max_length=2000)


class VolumePatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    category: Optional[VolumeCategory] = None
    remark: Optional[str] = Field(default=None, max_length=2000)


class VolumeOut(ORMModel):
    id: str
    project_id: str
    volume_no: str
    title: str
    category: str
    status: str
    handover_to: str
    handover_at: str
    handover_evidence: dict
    remark: str
    item_count: int = 0
    created_at: datetime


class ItemIn(BaseModel):
    document_id: str = Field(min_length=1, max_length=36)
    archive_code: str = Field(default="", max_length=64)
    order_no: Optional[int] = Field(default=None, ge=0, le=100000)
    note: str = Field(default="", max_length=500)
    # 对应归档目录中的哪个条目；为空表示未挂到任何目录条目
    catalog_item_id: str = Field(default="", max_length=36)


class ItemPatch(BaseModel):
    archive_code: Optional[str] = Field(default=None, max_length=64)
    order_no: Optional[int] = Field(default=None, ge=0, le=100000)
    note: Optional[str] = Field(default=None, max_length=500)
    catalog_item_id: Optional[str] = Field(default=None, max_length=36)


class ItemOut(ORMModel):
    id: str
    volume_id: str
    document_id: str
    document_version_id: Optional[str]
    order_no: int
    archive_code: str
    title_snapshot: str
    version_snapshot: int
    note: str
    document_status: str = ""
    catalog_item_id: Optional[str] = None
    created_at: datetime


class VolumeDetailOut(BaseModel):
    volume: VolumeOut
    items: list[ItemOut]


class ReorderIn(BaseModel):
    item_ids: list[str] = Field(default_factory=list)


class HandoverIn(BaseModel):
    handover_to: str = Field(min_length=1, max_length=255)
    handover_at: str = Field(default="", max_length=32)
    handover_evidence: dict = Field(default_factory=dict)


class LedgerOut(BaseModel):
    plan_id: Optional[str] = None
    summary: dict
    rows: list[dict]
    matrix: dict


class MissingOut(BaseModel):
    total: int
    items: list[dict]


class CatalogCoverageItemOut(BaseModel):
    """目录条目在本项目的覆盖情况；volume_id 为空表示尚未归档。"""
    catalog_item_id: str
    item_no: int
    category_code: str = ""
    name: str
    volume_id: Optional[str] = None
    archive_code: Optional[str] = None


class CatalogCoverageOut(BaseModel):
    catalog_code: str
    catalog_version: str
    total: int
    covered: int
    missing: int
    items: list[CatalogCoverageItemOut]
