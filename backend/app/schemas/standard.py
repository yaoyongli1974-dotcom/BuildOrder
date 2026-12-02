from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

VerificationState = Literal["unverified", "verified", "disputed"]
StandardCategory = Literal["national", "industry", "local", "group", "enterprise"]
StandardStatus = Literal["draft", "active", "superseded", "withdrawn"]


class StandardIn(BaseModel):
    code: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=255)
    category: StandardCategory = "local"
    issuer: str = Field(default="", max_length=255)
    region_code: str = Field(default="", max_length=12)
    professional: str = Field(default="", max_length=50)
    engineering_type: str = Field(default="", max_length=100)
    publication_date: Optional[date] = None
    effective_date: Optional[date] = None
    expiry_date: Optional[date] = None
    status: StandardStatus = "draft"
    verification_state: VerificationState = "unverified"
    verification_note: str = Field(default="", max_length=2000)
    source_url: str = Field(default="", max_length=500)
    scope_note: str = Field(default="", max_length=4000)


class StandardPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    category: Optional[StandardCategory] = None
    issuer: Optional[str] = Field(default=None, max_length=255)
    region_code: Optional[str] = Field(default=None, max_length=12)
    professional: Optional[str] = Field(default=None, max_length=50)
    engineering_type: Optional[str] = Field(default=None, max_length=100)
    publication_date: Optional[date] = None
    effective_date: Optional[date] = None
    expiry_date: Optional[date] = None
    status: Optional[StandardStatus] = None
    verification_state: Optional[VerificationState] = None
    verification_note: Optional[str] = Field(default=None, max_length=2000)
    source_url: Optional[str] = Field(default=None, max_length=500)
    scope_note: Optional[str] = Field(default=None, max_length=4000)


class StandardOut(ORMModel):
    id: str
    code: str
    name: str
    category: str
    issuer: str
    region_code: str
    professional: str
    engineering_type: str
    publication_date: Optional[date]
    effective_date: Optional[date]
    expiry_date: Optional[date]
    status: str
    verification_state: str
    verification_note: str
    source_url: str
    scope_note: str
    created_at: datetime
    updated_at: datetime


class StandardVersionIn(BaseModel):
    version_label: str = Field(min_length=1, max_length=60)
    effective_date: Optional[date] = None
    expiry_date: Optional[date] = None
    notes: str = Field(default="", max_length=4000)
    content_hash: str = Field(default="", max_length=64)


class StandardVersionOut(ORMModel):
    id: str
    standard_id: str
    version_label: str
    effective_date: Optional[date]
    expiry_date: Optional[date]
    status: str
    content_hash: str
    notes: str
    published_at: Optional[datetime]
    published_by: Optional[str]
    created_at: datetime


class StandardApplicabilityIn(BaseModel):
    engineering_type: str = Field(default="", max_length=100)
    professional: str = Field(default="", max_length=50)
    mandatory: bool = True
    note: str = Field(default="", max_length=2000)


class StandardApplicabilityOut(ORMModel):
    id: str
    standard_id: str
    engineering_type: str
    professional: str
    mandatory: bool
    note: str


class StandardSetMemberIn(BaseModel):
    standard_code: str = Field(min_length=1, max_length=120)
    standard_name: str = Field(default="", max_length=255)
    standard_id: Optional[str] = None
    mandatory: bool = True
    sort_order: int = Field(default=0, ge=0, le=100000)
    note: str = Field(default="", max_length=2000)


class StandardSetMemberOut(ORMModel):
    id: str
    set_id: str
    standard_id: Optional[str]
    standard_code: str
    standard_name: str
    mandatory: bool
    sort_order: int
    note: str


class StandardSetIn(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=255)
    region_code: str = Field(default="", max_length=12)
    professional: str = Field(default="", max_length=50)
    engineering_type: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=4000)
    members: list[StandardSetMemberIn] = Field(default_factory=list)


class StandardSetOut(ORMModel):
    id: str
    code: str
    name: str
    version: int
    region_code: str
    professional: str
    engineering_type: str
    description: str
    status: str
    published_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    members: list[StandardSetMemberOut] = Field(default_factory=list)


class StandardSetSummary(ORMModel):
    id: str
    code: str
    name: str
    version: int
    region_code: str
    professional: str
    engineering_type: str
    status: str
    member_count: int = 0


class ProjectStandardBindingIn(BaseModel):
    standard_set_id: Optional[str] = None
    region_code: Optional[str] = Field(default=None, max_length=12)
    professional_category: Optional[str] = Field(default=None, max_length=50)


StandardSetOut.model_rebuild()
