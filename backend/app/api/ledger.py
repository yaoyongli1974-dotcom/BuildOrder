"""v2.0 P5：资料台账 API。"""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.archive import LedgerOut, MissingOut
from app.services import ledger_service

router = APIRouter(tags=["资料台账"])


@router.get("/projects/{project_id}/ledger", response_model=LedgerOut, summary="资料台账")
def get_ledger(project_id: str, request: Request,
               plan_id: Optional[str] = None,
               status: Optional[str] = None,
               category_code: Optional[str] = None,
               keyword: Optional[str] = None,
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    return ledger_service.build_ledger(
        db, user, project_id, plan_id=plan_id, status=status,
        category_code=category_code, keyword=keyword, request=request)


@router.get("/projects/{project_id}/ledger/missing", response_model=MissingOut,
            summary="台账缺项清单")
def get_missing(project_id: str, plan_id: Optional[str] = None,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return ledger_service.missing_items(db, user, project_id, plan_id=plan_id)


@router.get("/projects/{project_id}/ledger/missing.csv", response_class=PlainTextResponse,
            summary="导出台账缺项清单（CSV）")
def export_missing(project_id: str, plan_id: Optional[str] = None,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    content = ledger_service.missing_csv(db, user, project_id, plan_id=plan_id)
    return PlainTextResponse(
        content, media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="ledger-missing.csv"'})
