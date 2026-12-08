"""v2.0 P8：检验批参考数据 API。"""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_system_admin
from app.schemas.inspection_lot import (
    InspectionLotImportIn, InspectionLotImportReportOut, InspectionLotListOut,
    InspectionLotLotOut, InspectionLotStandardOut,
)
from app.services import inspection_lot_service

router = APIRouter(tags=["检验批库"])


@router.get("/inspection-lots/standards", response_model=list[InspectionLotStandardOut],
            summary="已入库的检验批标准清单")
def list_standards(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return inspection_lot_service.summaries(db, user)


@router.get("/inspection-lots/lots", response_model=list[InspectionLotLotOut],
            summary="某标准下的检验批清单")
def list_lots(standard_code: str,
              standard_version: str = "",
              db: Session = Depends(get_db), user=Depends(get_current_user)):
    return inspection_lot_service.lots(db, user, standard_code, standard_version)


@router.get("/inspection-lots", response_model=InspectionLotListOut,
            summary="检验批检查项目（按标准/检验批/类别/关键词筛选）")
def list_items(
    standard_code: Optional[str] = Query(default=None),
    standard_version: Optional[str] = Query(default=None),
    lot_name: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db), user=Depends(get_current_user),
):
    filters = dict(standard_code=standard_code, standard_version=standard_version,
                   lot_name=lot_name, category=category, q=q)
    return {"total": inspection_lot_service.count_items(db, user, **filters),
            "items": inspection_lot_service.list_items(
                db, user, limit=limit, offset=offset, **filters)}


@router.post("/inspection-lots/import", response_model=InspectionLotImportReportOut,
             summary="导入检验批参考数据（仅系统管理员）")
def import_items(payload: InspectionLotImportIn, request: Request,
                 db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    return inspection_lot_service.import_items(
        db, admin, [row.model_dump() for row in payload.items], request=request,
        dry_run=payload.dry_run, replace_lots=payload.replace_lots)
