"""v2.0 P4：质量验收台账 API。"""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.common import MessageOut
from app.schemas.quality_record import (
    AcceptanceIn, AcceptanceOut, InspectionBatchIn, InspectionBatchOut, InspectionBatchPatch,
    InspectionConcludeIn, InspectionLotCoverageOut, MaterialIn, MaterialOut, MaterialPatch,
    TestIn, TestOut, TestPatch,
)
from app.services import quality_record_service

router = APIRouter(tags=["质量验收"])


# ------------------------------------------------------------------ 检验批
@router.get("/projects/{project_id}/inspection-batches", response_model=list[InspectionBatchOut],
            summary="检验批列表")
def list_batches(project_id: str, conclusion: str = "", node_id: str = "", keyword: str = "",
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    return quality_record_service.list_batches(
        db, user, project_id, conclusion=conclusion or None,
        node_id=node_id or None, keyword=keyword)


@router.get("/projects/{project_id}/inspection-lot-coverage",
            response_model=InspectionLotCoverageOut,
            summary="检验批库对照：本项目已建检验批与缺项")
def inspection_lot_coverage(project_id: str, standard_code: str, standard_version: str = "",
                            db: Session = Depends(get_db), user=Depends(get_current_user)):
    return quality_record_service.coverage(db, user, project_id, standard_code, standard_version)


@router.post("/projects/{project_id}/inspection-batches", response_model=InspectionBatchOut,
             status_code=201, summary="新建检验批")
def create_batch(project_id: str, payload: InspectionBatchIn, request: Request,
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    return quality_record_service.create_batch(db, user, request, project_id, payload)


@router.patch("/projects/{project_id}/inspection-batches/{batch_id}",
              response_model=InspectionBatchOut, summary="修改检验批")
def update_batch(project_id: str, batch_id: str, payload: InspectionBatchPatch,
                 request: Request, db: Session = Depends(get_db),
                 user=Depends(get_current_user)):
    return quality_record_service.update_batch(db, user, request, project_id, batch_id, payload)


@router.delete("/projects/{project_id}/inspection-batches/{batch_id}",
               response_model=MessageOut, summary="删除检验批")
def delete_batch(project_id: str, batch_id: str, request: Request,
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    quality_record_service.delete_batch(db, user, request, project_id, batch_id)
    return {"message": "检验批已删除"}


@router.post("/projects/{project_id}/inspection-batches/{batch_id}:conclude",
             response_model=InspectionBatchOut, summary="录入检验批结论")
def conclude_batch(project_id: str, batch_id: str, payload: InspectionConcludeIn,
                   request: Request, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    return quality_record_service.conclude_batch(db, user, request, project_id, batch_id, payload)


# ------------------------------------------------------------------ 材料
@router.get("/projects/{project_id}/materials", response_model=list[MaterialOut],
            summary="材料进场记录")
def list_materials(project_id: str, recheck: Optional[bool] = None, keyword: str = "",
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    return quality_record_service.list_materials(db, user, project_id, recheck=recheck,
                                                 keyword=keyword)


@router.post("/projects/{project_id}/materials", response_model=MaterialOut, status_code=201,
             summary="新建材料进场记录")
def create_material(project_id: str, payload: MaterialIn, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    return quality_record_service.create_material(db, user, request, project_id, payload)


@router.patch("/projects/{project_id}/materials/{material_id}", response_model=MaterialOut,
              summary="修改材料记录")
def update_material(project_id: str, material_id: str, payload: MaterialPatch,
                    request: Request, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    return quality_record_service.update_material(db, user, request, project_id, material_id,
                                                  payload)


@router.delete("/projects/{project_id}/materials/{material_id}", response_model=MessageOut,
               summary="删除材料记录")
def delete_material(project_id: str, material_id: str, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    quality_record_service.delete_material(db, user, request, project_id, material_id)
    return {"message": "材料记录已删除"}


# ------------------------------------------------------------------ 试验
@router.get("/projects/{project_id}/tests", response_model=list[TestOut], summary="试验记录")
def list_tests(project_id: str, test_type: str = "", result: str = "",
               material_id: str = "", db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    return quality_record_service.list_tests(db, user, project_id, test_type=test_type,
                                             result=result, material_id=material_id or None)


@router.post("/projects/{project_id}/tests", response_model=TestOut, status_code=201,
             summary="新建试验记录")
def create_test(project_id: str, payload: TestIn, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return quality_record_service.create_test(db, user, request, project_id, payload)


@router.patch("/projects/{project_id}/tests/{test_id}", response_model=TestOut,
              summary="修改试验记录")
def update_test(project_id: str, test_id: str, payload: TestPatch, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return quality_record_service.update_test(db, user, request, project_id, test_id, payload)


@router.delete("/projects/{project_id}/tests/{test_id}", response_model=MessageOut,
               summary="删除试验记录")
def delete_test(project_id: str, test_id: str, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    quality_record_service.delete_test(db, user, request, project_id, test_id)
    return {"message": "试验记录已删除"}


# ------------------------------------------------------------------ 验收
@router.get("/projects/{project_id}/acceptance-records", response_model=list[AcceptanceOut],
            summary="验收记录")
def list_acceptances(project_id: str, batch_id: str = "", db: Session = Depends(get_db),
                     user=Depends(get_current_user)):
    return quality_record_service.list_acceptances(db, user, project_id, batch_id or None)


@router.post("/projects/{project_id}/acceptance-records", response_model=AcceptanceOut,
             status_code=201, summary="新建验收记录")
def create_acceptance(project_id: str, payload: AcceptanceIn, request: Request,
                      db: Session = Depends(get_db), user=Depends(get_current_user)):
    return quality_record_service.create_acceptance(db, user, request, project_id, payload)


@router.delete("/projects/{project_id}/acceptance-records/{acceptance_id}",
               response_model=MessageOut, summary="删除验收记录")
def delete_acceptance(project_id: str, acceptance_id: str, request: Request,
                      db: Session = Depends(get_db), user=Depends(get_current_user)):
    quality_record_service.delete_acceptance(db, user, request, project_id, acceptance_id)
    return {"message": "验收记录已删除"}


@router.get("/projects/{project_id}/quality-records/summary", summary="质量台账汇总")
def quality_summary(project_id: str, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    return quality_record_service.summary(db, user, project_id)
