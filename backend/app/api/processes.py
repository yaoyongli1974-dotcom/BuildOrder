"""v2.0 P2：施工工序、依赖与工序-资料规则 API。"""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.common import MessageOut
from app.schemas.process import (
    DependencyIn, DependencyOut, ProcessIn, ProcessOut, ProcessPatch, ProcessTransitionIn,
    RuleIn, RuleOut, RulePatch,
)
from app.services import process_service

router = APIRouter(tags=["施工工序"])


@router.get("/projects/{project_id}/processes", response_model=list[ProcessOut], summary="工序列表")
def list_processes(project_id: str, status: str = "", stage: str = "", node_id: str = "",
                   search: str = "", db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return process_service.list_processes(
        db, user, project_id, status=status, stage=stage, node_id=node_id, search=search)


@router.post("/projects/{project_id}/processes", response_model=ProcessOut,
             status_code=201, summary="新建工序")
def create_process(project_id: str, payload: ProcessIn, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.create_process(db, user, request, project_id, payload)


@router.get("/processes/{process_id}", response_model=ProcessOut, summary="工序详情")
def get_process(process_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.get_process(db, user, process_id)


@router.patch("/processes/{process_id}", response_model=ProcessOut, summary="修改工序")
def update_process(process_id: str, payload: ProcessPatch, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.update_process(db, user, request, process_id, payload)


@router.delete("/processes/{process_id}", response_model=MessageOut, summary="删除工序")
def delete_process(process_id: str, request: Request, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    process_service.delete_process(db, user, request, process_id)
    return MessageOut(message="工序已删除")


@router.post("/processes/{process_id}:start", response_model=ProcessOut, summary="开始工序")
def start_process(process_id: str, payload: ProcessTransitionIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.start_process(db, user, request, process_id,
                                         force=payload.force, reason=payload.reason)


@router.post("/processes/{process_id}:complete", response_model=ProcessOut, summary="完成工序")
def complete_process(process_id: str, payload: ProcessTransitionIn, request: Request,
                     db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.complete_process(db, user, request, process_id,
                                            force=payload.force, reason=payload.reason)


@router.get("/processes/{process_id}/dependencies", response_model=list[DependencyOut],
            summary="工序前置依赖")
def list_dependencies(process_id: str, db: Session = Depends(get_db),
                      user=Depends(get_current_user)):
    return process_service.list_dependencies(db, user, process_id)


@router.post("/processes/{process_id}/dependencies", response_model=DependencyOut,
             status_code=201, summary="新增依赖")
def add_dependency(process_id: str, payload: DependencyIn, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.add_dependency(db, user, request, process_id, payload)


@router.delete("/processes/{process_id}/dependencies/{dep_id}", response_model=MessageOut,
               summary="删除依赖")
def remove_dependency(process_id: str, dep_id: str, request: Request,
                      db: Session = Depends(get_db), user=Depends(get_current_user)):
    process_service.remove_dependency(db, user, request, process_id, dep_id)
    return MessageOut(message="依赖已删除")


@router.get("/projects/{project_id}/process-rules", response_model=list[RuleOut],
            summary="工序资料规则列表")
def list_rules(project_id: str, process_id: str = "", active: Optional[bool] = None,
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.list_rules(db, user, project_id, process_id=process_id, active=active)


@router.post("/projects/{project_id}/process-rules", response_model=RuleOut,
             status_code=201, summary="新增工序资料规则")
def create_rule(project_id: str, payload: RuleIn, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.create_rule(db, user, request, project_id, payload)


@router.patch("/process-rules/{rule_id}", response_model=RuleOut, summary="修改工序资料规则")
def update_rule(rule_id: str, payload: RulePatch, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return process_service.update_rule(db, user, request, rule_id, payload)


@router.delete("/process-rules/{rule_id}", response_model=MessageOut, summary="删除工序资料规则")
def delete_rule(rule_id: str, request: Request, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    process_service.delete_rule(db, user, request, rule_id)
    return MessageOut(message="工序资料规则已删除")
