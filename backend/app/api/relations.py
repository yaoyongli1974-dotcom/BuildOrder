"""v2.0 P3：资料业务关联 API。"""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.schemas.common import MessageOut
from app.schemas.relation import RelationIn, RelationListOut, RelationMapOut, RelationOut
from app.services import relation_service

router = APIRouter(tags=["资料关联"])


@router.get("/documents/{document_id}/relations", response_model=RelationListOut,
            summary="资料关联列表（出/入）")
def list_relations(document_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return relation_service.list_relations(db, user, document_id)


@router.post("/documents/{document_id}/relations", response_model=RelationOut,
             status_code=201, summary="建立资料关联")
def add_relation(document_id: str, payload: RelationIn, request: Request,
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    return relation_service.add_relation(db, user, request, document_id, payload)


@router.delete("/documents/{document_id}/relations/{relation_id}", response_model=MessageOut,
               summary="解除资料关联")
def remove_relation(document_id: str, relation_id: str, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    relation_service.remove_relation(db, user, request, document_id, relation_id)
    return MessageOut(message="关联已解除")


@router.get("/projects/{project_id}/relation-map", response_model=RelationMapOut,
            summary="项目资料关联图")
def relation_map(project_id: str, db: Session = Depends(get_db),
                 user=Depends(get_current_user)):
    return relation_service.relation_map(db, user, project_id)
