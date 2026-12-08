"""v2.1 资料员模式 API。"""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.services import form_workbench_service

router = APIRouter(tags=["资料员模式"])


class FormSaveIn(BaseModel):
    data: dict = Field(default_factory=dict)
    structure_node_id: Optional[str] = None
    status: str = Field(default="editing", pattern="^(draft|editing|completed)$")


class FormGenerateIn(BaseModel):
    structure_node_id: Optional[str] = None


@router.get("/projects/{project_id}/form-workbench",
            summary="资料员模式：五张表清单与已填状态")
def get_workbench(project_id: str, structure_node_id: Optional[str] = None,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return form_workbench_service.workbench(db, user, project_id, structure_node_id)


@router.post("/projects/{project_id}/form-workbench/{form_code}:save",
             summary="资料员模式：保存一张表")
def save_form(project_id: str, form_code: str, payload: FormSaveIn, request: Request,
              db: Session = Depends(get_db), user=Depends(get_current_user)):
    return form_workbench_service.save_form(
        db, user, request, project_id, form_code, payload.data,
        payload.structure_node_id, payload.status)


@router.post("/projects/{project_id}/form-workbench/{form_code}:generate",
             summary="资料员模式：从上游表生成一张表")
def generate_form(project_id: str, form_code: str, payload: FormGenerateIn,
                  request: Request, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    return form_workbench_service.generate_form(
        db, user, request, project_id, form_code, payload.structure_node_id)
