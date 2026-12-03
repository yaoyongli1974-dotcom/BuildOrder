"""v2.0 P5：资料组卷与竣工交付 API。"""
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.archive import (
    CatalogCoverageOut, HandoverIn, ItemIn, ItemOut, ItemPatch, ReorderIn,
    VolumeDetailOut, VolumeIn, VolumeOut, VolumePatch,
)
from app.services import archive_service

router = APIRouter(tags=["资料组卷"])


@router.get("/projects/{project_id}/archive-volumes", response_model=list[VolumeOut],
            summary="案卷列表")
def list_volumes(project_id: str, db: Session = Depends(get_db),
                 user=Depends(get_current_user)):
    return archive_service.list_volumes(db, user, project_id)


@router.post("/projects/{project_id}/archive-volumes", response_model=VolumeOut,
             status_code=201, summary="新建案卷")
def create_volume(project_id: str, payload: VolumeIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return archive_service.create_volume(db, user, request, project_id, payload)


@router.get("/projects/{project_id}/archive-volumes/{volume_id}",
            response_model=VolumeDetailOut, summary="案卷详情")
def get_volume(project_id: str, volume_id: str, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return archive_service.get_volume(db, user, volume_id)


@router.patch("/projects/{project_id}/archive-volumes/{volume_id}",
              response_model=VolumeOut, summary="修改案卷（仅草稿）")
def update_volume(project_id: str, volume_id: str, payload: VolumePatch, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return archive_service.update_volume(db, user, request, volume_id, payload)


@router.delete("/projects/{project_id}/archive-volumes/{volume_id}", summary="删除案卷（仅草稿）")
def delete_volume(project_id: str, volume_id: str, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    archive_service.delete_volume(db, user, request, volume_id)
    return {"message": "案卷已删除"}


@router.get("/projects/{project_id}/archive-volumes/{volume_id}/items",
            response_model=list[ItemOut], summary="卷内目录")
def list_items(project_id: str, volume_id: str, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return archive_service.list_items(db, user, volume_id)


@router.post("/projects/{project_id}/archive-volumes/{volume_id}/items",
             response_model=ItemOut, status_code=201, summary="加入卷内资料")
def add_item(project_id: str, volume_id: str, payload: ItemIn, request: Request,
             db: Session = Depends(get_db), user=Depends(get_current_user)):
    return archive_service.add_item(db, user, request, volume_id, payload)


@router.patch("/projects/{project_id}/archive-items/{item_id}", response_model=ItemOut,
              summary="修改卷内条目（仅草稿）")
def update_item(project_id: str, item_id: str, payload: ItemPatch, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return archive_service.update_item(db, user, request, item_id, payload)


@router.delete("/projects/{project_id}/archive-items/{item_id}", summary="移出卷内资料（仅草稿）")
def remove_item(project_id: str, item_id: str, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    archive_service.remove_item(db, user, request, item_id)
    return {"message": "已移出案卷"}


@router.post("/projects/{project_id}/archive-volumes/{volume_id}:reorder",
             response_model=list[ItemOut], summary="调整卷内顺序（仅草稿）")
def reorder_items(project_id: str, volume_id: str, payload: ReorderIn, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    return archive_service.reorder_items(db, user, request, volume_id, payload.item_ids)


@router.post("/projects/{project_id}/archive-volumes/{volume_id}:lock",
             response_model=VolumeOut, summary="锁定案卷")
def lock_volume(project_id: str, volume_id: str, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return archive_service.lock_volume(db, user, request, volume_id)


@router.post("/projects/{project_id}/archive-volumes/{volume_id}:handover",
             response_model=VolumeOut, summary="移交签收")
def handover(project_id: str, volume_id: str, payload: HandoverIn, request: Request,
             db: Session = Depends(get_db), user=Depends(get_current_user)):
    return archive_service.handover(db, user, request, volume_id, payload)


@router.get("/projects/{project_id}/archive-volumes/{volume_id}/export",
            summary="导出交付包（zip：manifest + 卷内目录）")
def export_package(project_id: str, volume_id: str, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    content, _ = archive_service.export_package(db, user, request, volume_id)
    return Response(content, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="archive-volume.zip"'})


@router.get("/projects/{project_id}/archive-summary", summary="组卷汇总")
def archive_summary(project_id: str, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    return archive_service.summary(db, user, project_id)


@router.get("/projects/{project_id}/archive-catalog-coverage",
            response_model=CatalogCoverageOut,
            summary="归档目录缺项对照（仅统计目录中标记为归档保存的条目）")
def archive_catalog_coverage(project_id: str, catalog_code: str, catalog_version: str = "",
                             db: Session = Depends(get_db),
                             user=Depends(get_current_user)):
    return archive_service.coverage(db, user, project_id, catalog_code, catalog_version)
