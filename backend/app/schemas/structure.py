from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class StructureNodeIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_id: Optional[str] = None
    code: str = Field(default="", max_length=100)
    node_type: str = Field(default="unit", max_length=50)
    sort_order: int = Field(default=0, ge=0, le=100000)
    remark: str = Field(default="", max_length=500)
    attributes: dict = Field(default_factory=dict)


class StructureNodeOut(ORMModel):
    id: str
    project_id: str
    parent_id: Optional[str]
    name: str
    code: str
    node_type: str
    sort_order: int
    remark: str
    attributes: dict = Field(default_factory=dict)
    children: list["StructureNodeOut"] = Field(default_factory=list)
    document_count: int = 0


class ReorderIn(BaseModel):
    node_ids: list[str]


StructureNodeOut.model_rebuild()
