from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    code: str = Field(min_length=1, max_length=100)
    build_unit: str = Field(default="", max_length=255)
    construction_unit: str = Field(default="", max_length=255)
    supervision_unit: str = Field(default="", max_length=255)
    design_unit: str = Field(default="", max_length=255)
    survey_unit: str = Field(default="", max_length=255)
    address: str = Field(default="", max_length=500)
    project_type: str = Field(default="", max_length=100)
    structure_type: str = Field(default="", max_length=100)
    building_area: Optional[float] = None
    floors: Optional[int] = None
    start_date: Optional[str] = None
    planned_end_date: Optional[str] = None
    project_manager: str = Field(default="", max_length=100)
    remarks: str = Field(default="", max_length=5000)
    basic_info: dict = Field(default_factory=dict)
    organization_id: Optional[str] = None


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=255)
    build_unit: Optional[str] = None
    construction_unit: Optional[str] = None
    supervision_unit: Optional[str] = None
    design_unit: Optional[str] = None
    survey_unit: Optional[str] = None
    address: Optional[str] = None
    project_type: Optional[str] = None
    structure_type: Optional[str] = None
    building_area: Optional[float] = None
    floors: Optional[int] = None
    start_date: Optional[str] = None
    planned_end_date: Optional[str] = None
    project_manager: Optional[str] = None
    remarks: Optional[str] = None
    basic_info: Optional[dict] = None
    change_reason: Optional[str] = Field(default=None, max_length=500)


class ProjectOut(ORMModel):
    id: str
    name: str
    code: str
    build_unit: str
    construction_unit: str
    supervision_unit: str
    status: str
    address: str
    project_type: str
    building_area: Optional[float]
    floors: Optional[int]
    start_date: Optional[str]
    planned_end_date: Optional[str]
    project_manager: str
    basic_info: dict
    owner_id: str
    organization_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class MemberIn(BaseModel):
    user_id: str
    role: str = Field(default="viewer", pattern="^(owner|reviewer|editor|viewer)$")


class MemberUpdate(BaseModel):
    role: str = Field(pattern="^(owner|reviewer|editor|viewer)$")
    permissions: Optional[dict] = None


class MemberOut(ORMModel):
    id: str
    project_id: str
    user_id: str
    role: str
    permissions: dict = Field(default_factory=dict)
    username: str = ""
    full_name: str = ""
    email: str = ""
