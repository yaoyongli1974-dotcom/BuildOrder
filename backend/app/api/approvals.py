"""v2.0 P4：资料审核链与业务签认 API。"""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.approval import (
    DecideIn, DocumentApprovalOut, RevokeSignatureIn, SignatureIn, SignatureOut, SubmitIn,
    TaskDetailOut, TaskOut, WithdrawIn,
)
from app.schemas.common import MessageOut
from app.services import approval_service

router = APIRouter(tags=["审核签认"])


@router.post("/documents/{document_id}:submit", response_model=DocumentApprovalOut,
             summary="提交资料审核")
def submit_document(document_id: str, payload: SubmitIn, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    approval_service.submit(db, user, request, document_id, payload)
    return approval_service.document_approvals(db, user, document_id)


@router.post("/documents/{document_id}:withdraw", response_model=DocumentApprovalOut,
             summary="撤回资料审核")
def withdraw_document(document_id: str, payload: WithdrawIn, request: Request,
                      db: Session = Depends(get_db), user=Depends(get_current_user)):
    approval_service.withdraw(db, user, request, document_id, payload)
    return approval_service.document_approvals(db, user, document_id)


@router.get("/documents/{document_id}/approvals", response_model=DocumentApprovalOut,
            summary="资料审核与签认记录")
def document_approvals(document_id: str, db: Session = Depends(get_db),
                       user=Depends(get_current_user)):
    return approval_service.document_approvals(db, user, document_id)


@router.post("/approval-tasks/{task_id}:decide", response_model=TaskOut,
             summary="审核通过或退回")
def decide(task_id: str, payload: DecideIn, request: Request,
           db: Session = Depends(get_db), user=Depends(get_current_user)):
    return approval_service.decide(db, user, request, task_id, payload)


@router.get("/projects/{project_id}/approval-tasks", response_model=list[TaskDetailOut],
            summary="项目审核任务")
def project_tasks(project_id: str, status: str = "", db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    return approval_service.project_tasks(db, user, project_id, status)


@router.get("/me/approvals", response_model=list[TaskDetailOut], summary="待我审核")
def my_approvals(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return approval_service.my_tasks(db, user)


@router.post("/documents/{document_id}:sign", response_model=SignatureOut, status_code=201,
             summary="业务签认（非电子签章）")
def sign_document(document_id: str, payload: SignatureIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return approval_service.sign(db, user, request, document_id, payload)


@router.post("/signatures/{signature_id}:revoke", response_model=SignatureOut,
             summary="作废签认")
def revoke_signature(signature_id: str, payload: RevokeSignatureIn, request: Request,
                     db: Session = Depends(get_db), user=Depends(get_current_user)):
    return approval_service.revoke_signature(db, user, request, signature_id, payload.reason)
