"""v2.0 P3：资料业务关联 Schema。"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

RelationCode = Literal[
    "basis", "supports", "summarizes", "attachment", "prerequisite", "corrects", "copy",
]


class RelationIn(BaseModel):
    target_id: str = Field(min_length=1, max_length=36)
    relation_code: RelationCode = "supports"
    required: bool = False
    meta: dict = Field(default_factory=dict)


class RelationDocument(BaseModel):
    id: str
    title: str
    status: str
    category_id: Optional[str] = None
    structure_node_id: Optional[str] = None
    plan_item_id: Optional[str] = None


class RelationOut(ORMModel):
    id: str
    from_document_id: str
    to_document_id: str
    relation_type: str
    relation_code: str
    required: bool
    meta: dict = Field(default_factory=dict)
    created_by: str = ""
    document: Optional[RelationDocument] = None


class RelationListOut(BaseModel):
    document_id: str
    outgoing: list[RelationOut] = Field(default_factory=list)
    incoming: list[RelationOut] = Field(default_factory=list)


class RelationEdge(BaseModel):
    id: str
    source: str
    target: str
    relation_code: str
    required: bool


class RelationMapOut(BaseModel):
    project_id: str
    nodes: list[RelationDocument] = Field(default_factory=list)
    edges: list[RelationEdge] = Field(default_factory=list)
