"""v2.0 P7：归档目录参考数据 API。"""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_system_admin
from app.schemas.archive_catalog import (
    CatalogImportIn, CatalogImportReportOut, CatalogItemOut, CatalogSummaryOut,
)
from app.services import archive_catalog_service

router = APIRouter(tags=["归档目录"])


@router.get("/archive-catalog", response_model=list[CatalogSummaryOut],
            summary="已导入的归档目录清单")
def list_catalogs(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return archive_catalog_service.summaries(db, user)


@router.get("/archive-catalog/items", response_model=list[CatalogItemOut],
            summary="归档目录条目（按标准/类别/关键词筛选）")
def list_items(
    catalog_code: Optional[str] = Query(default=None),
    catalog_version: Optional[str] = Query(default=None),
    category_code: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db), user=Depends(get_current_user),
):
    return archive_catalog_service.list_items(
        db, user, catalog_code=catalog_code, catalog_version=catalog_version,
        category_code=category_code, q=q, limit=limit, offset=offset)


@router.post("/archive-catalog/import", response_model=CatalogImportReportOut,
             summary="导入归档目录条目（仅系统管理员）")
def import_items(payload: CatalogImportIn, request: Request,
                 db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    return archive_catalog_service.import_items(
        db, admin, [row.model_dump() for row in payload.items], request=request,
        dry_run=payload.dry_run, overwrite=payload.overwrite)
