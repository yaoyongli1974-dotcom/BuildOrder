"""地区/专业标准、标准版本、标准包与工程绑定 API（v2.0 P1）。"""
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.common import Page
from app.schemas.standard import (
    ProjectStandardBindingIn,
    StandardApplicabilityIn,
    StandardApplicabilityOut,
    StandardIn,
    StandardOut,
    StandardPatch,
    StandardSetIn,
    StandardSetMemberOut,
    StandardSetOut,
    StandardSetSummary,
    StandardVersionIn,
    StandardVersionOut,
)
from app.services import standard_service

router = APIRouter(tags=["标准规范"])


# ------------------------------------------------------------------ 标准主数据
@router.get("/standards", response_model=Page[StandardOut], summary="标准列表")
def list_standards(
    search: str = "",
    category: str = "",
    region_code: str = "",
    professional: str = "",
    verification_state: str = "",
    status: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    data = standard_service.list_standards(
        db, search=search, category=category, region_code=region_code,
        professional=professional,
        verification_state=verification_state, status=status,
        page=page, page_size=page_size,
    )
    total = data["total"]
    return {
        **data,
        "pages": (total + page_size - 1) // page_size if page_size else 0,
    }


@router.get("/standards/{standard_id}", response_model=StandardOut, summary="标准详情")
def get_standard(standard_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return standard_service.get_standard(db, standard_id)


@router.post("/standards", response_model=StandardOut, status_code=201, summary="新建标准")
def create_standard(payload: StandardIn, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    return standard_service.create_standard(db, user, request, payload.model_dump())


@router.patch("/standards/{standard_id}", response_model=StandardOut, summary="更新标准")
def update_standard(standard_id: str, payload: StandardPatch, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    return standard_service.update_standard(
        db, user, request, standard_id, payload.model_dump(exclude_unset=True)
    )


@router.get("/standards/{standard_id}/versions", response_model=list[StandardVersionOut],
            summary="标准版本列表")
def list_versions(standard_id: str, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    return standard_service.list_versions(db, standard_id)


@router.post("/standards/{standard_id}/versions", response_model=StandardVersionOut,
             status_code=201, summary="新增标准版本")
def add_version(standard_id: str, payload: StandardVersionIn, request: Request,
                db: Session = Depends(get_db), user=Depends(get_current_user)):
    return standard_service.add_version(db, user, request, standard_id, payload.model_dump())


@router.post("/standards/{standard_id}/versions/{version_id}:publish",
             response_model=StandardVersionOut, summary="发布标准版本")
def publish_version(standard_id: str, version_id: str, request: Request,
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    return standard_service.publish_version(db, user, request, standard_id, version_id)


@router.get("/standards/{standard_id}/applicability",
            response_model=list[StandardApplicabilityOut], summary="标准适用范围")
def list_applicability(standard_id: str, db: Session = Depends(get_db),
                        user=Depends(get_current_user)):
    return standard_service.list_applicability(db, standard_id)


@router.post("/standards/{standard_id}/applicability",
             response_model=StandardApplicabilityOut, status_code=201,
             summary="新增标准适用范围")
def add_applicability(standard_id: str, payload: StandardApplicabilityIn, request: Request,
                       db: Session = Depends(get_db), user=Depends(get_current_user)):
    return standard_service.add_applicability(
        db, user, request, standard_id, payload.model_dump()
    )


# ------------------------------------------------------------------ 标准包
@router.get("/standard-sets", response_model=list[StandardSetSummary], summary="标准包列表")
def list_sets(region_code: str = "", professional: str = "", status: str = "",
              search: str = "", db: Session = Depends(get_db), user=Depends(get_current_user)):
    return standard_service.list_sets(
        db, region_code=region_code, professional=professional, status=status, search=search
    )


@router.get("/standard-sets/{set_id}", response_model=StandardSetOut, summary="标准包详情")
def get_set(set_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    row, members = standard_service.get_set(db, set_id)
    data = StandardSetOut.model_validate(row).model_dump()
    data["members"] = [StandardSetMemberOut.model_validate(m).model_dump() for m in members]
    return data


@router.post("/standard-sets", response_model=StandardSetOut, status_code=201,
             summary="创建标准包（新版本）")
def create_set(payload: StandardSetIn, request: Request,
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    row = standard_service.create_set(db, user, request, payload.model_dump())
    return get_set(row.id, db=db, user=user)


@router.post("/standard-sets/{set_id}:publish", response_model=StandardSetOut,
             summary="发布标准包")
def publish_set(set_id: str, request: Request, db: Session = Depends(get_db),
                user=Depends(get_current_user)):
    row = standard_service.publish_set(db, user, request, set_id)
    return get_set(row.id, db=db, user=user)


# ------------------------------------------------------------------ 工程绑定
@router.put("/projects/{project_id}/standard-binding", response_model=dict,
            summary="工程绑定标准包/地区/专业")
def bind_project(project_id: str, payload: ProjectStandardBindingIn, request: Request,
                 db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = standard_service.bind_project(
        db, user, request, project_id, payload.model_dump(exclude_unset=True)
    )
    return {
        "id": project.id,
        "region_code": project.region_code,
        "professional_category": project.professional_category,
        "standard_set_id": project.standard_set_id,
    }


@router.get("/projects/{project_id}/standard-set", response_model=StandardSetOut | None,
            summary="工程当前生效标准包")
def project_standard_set(project_id: str, db: Session = Depends(get_db),
                         user=Depends(get_current_user)):
    project = standard_service.check_project_access(db, user, project_id)
    row = standard_service.resolve_set_for_project(db, project)
    if not row:
        return None
    return get_set(row.id, db=db, user=user)
