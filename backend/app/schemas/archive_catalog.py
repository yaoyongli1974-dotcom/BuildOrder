"""v2.0 P7：归档目录参考数据 Schema。"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

SAVE_STATE_LABELS = {
    "archive": "归档保存",
    "process": "过程保存",
    "none": "无标记",
    "unknown": "待确认",
}
SAVE_SYMBOLS = {"●": "archive", "○": "process", "": "none", "?": "unknown"}


class CatalogItemIn(BaseModel):
    # 单行字段不做强校验：缺字段或符号非法由服务层逐行判 rejected，
    # 避免一条脏数据导致整批 422（与条文导入保持一致的取舍）。
    catalog_code: str = Field(default="", max_length=64)
    catalog_version: str = Field(default="", max_length=60)
    item_no: int = 0
    page_no: Optional[int] = None
    category_code: str = Field(default="", max_length=16)
    category_name: str = Field(default="", max_length=100)
    group_title: str = Field(default="", max_length=100)
    name: str = Field(default="", max_length=500)
    source: str = Field(default="", max_length=255)
    construction_state: str = Field(default="none", max_length=16)
    supervision_state: str = Field(default="none", max_length=16)
    owner_state: str = Field(default="none", max_length=16)
    archive_state: str = Field(default="none", max_length=16)
    note: str = Field(default="", max_length=500)


class CatalogImportIn(BaseModel):
    items: list[CatalogItemIn] = Field(min_length=1, max_length=2000)
    dry_run: bool = False
    overwrite: bool = True


class CatalogImportRowOut(BaseModel):
    index: int
    catalog_code: str
    catalog_version: str
    item_no: int
    name: str
    action: Literal["created", "updated", "skipped", "conflict", "rejected"]
    reason: str = ""
    warnings: list[str] = Field(default_factory=list)


class CatalogImportReportOut(BaseModel):
    created: int
    updated: int
    skipped: int
    conflict: int
    rejected: int
    dry_run: bool
    rows: list[CatalogImportRowOut]
    note: str = ""


class CatalogItemOut(ORMModel):
    id: str
    catalog_code: str
    catalog_version: str
    item_no: int
    page_no: Optional[int] = None
    category_code: str
    category_name: str
    group_title: str
    name: str
    source: str
    construction_state: str
    supervision_state: str
    owner_state: str
    archive_state: str
    note: str


class CatalogSummaryOut(BaseModel):
    catalog_code: str
    catalog_version: str
    total: int
    archived: int
    unknown: int
