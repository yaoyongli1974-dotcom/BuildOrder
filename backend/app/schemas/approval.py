"""v2.0 P4：审核、签认 Schema。"""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel

StepRole = Literal["self_check", "project_review", "supervisor", "client"]
TaskStatus = Literal["pending", "in_progress", "approved", "returned", "cancelled"]
Decision = Literal["approved", "returned"]


class ApprovalStepIn(BaseModel):
    role: StepRole
    assignee_id: Optional[str] = None


class SubmitIn(BaseModel):
    steps: list[ApprovalStepIn] = Field(default_factory=list)
    due_days: Optional[int] = Field(default=None, ge=0, le=90)
    comment: str = Field(default="", max_length=2000)


class DecideIn(BaseModel):
    decision: Decision
    comment: str = Field(default="", max_length=2000)


class WithdrawIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class TaskOut(ORMModel):
    id: str
    project_id: str
    document_id: str
    document_version_id: Optional[str]
    step_no: int
    step_role: str
    assignee_id: Optional[str]
    status: str
    round: int
    due_at: Optional[datetime]
    completed_at: Optional[datetime]
    comment: str
    created_at: datetime


class TaskDetailOut(BaseModel):
    id: str
    project_id: str
    project_name: str = ""
    document_id: str
    document_title: str = ""
    document_status: str = ""
    step_no: int
    step_role: str
    assignee_id: Optional[str] = None
    status: str
    round: int
    due_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


class ApprovalRecordOut(ORMModel):
    id: str
    task_id: str
    decision: str
    comment: str
    decided_by: Optional[str]
    decided_at: Optional[datetime]
    document_version_id: Optional[str]
    round: int


class DocumentApprovalOut(BaseModel):
    document_id: str
    document_status: str
    workflow_state: str
    stale_review: bool
    round: int = 0
    tasks: list[TaskOut] = Field(default_factory=list)
    records: list[ApprovalRecordOut] = Field(default_factory=list)
    signatures: list["SignatureOut"] = Field(default_factory=list)


class SignatureIn(BaseModel):
    signer_name: str = Field(default="", max_length=128)
    signer_role: str = Field(default="", max_length=32)
    evidence: dict = Field(default_factory=dict)


class SignatureOut(ORMModel):
    id: str
    project_id: str
    document_id: str
    document_version_id: str
    signer_id: Optional[str]
    signer_role: str
    signer_name: str
    signed_at: Optional[datetime]
    signature_kind: str
    evidence: dict
    revoked_at: Optional[datetime]
    revoke_reason: str


class RevokeSignatureIn(BaseModel):
    reason: str = Field(default="", max_length=500)


DocumentApprovalOut.model_rebuild()
