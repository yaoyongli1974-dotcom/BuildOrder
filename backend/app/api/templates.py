from typing import Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.database import get_db
from app.core.deps import get_current_user, get_pagination, require_system_admin
from app.schemas.common import MessageOut, Page
from app.schemas.template import (
    TemplateCreate, TemplateOut, TemplateVersionOut, ValidationResult, VersionCreate,
)
from app.services import template_service

router = APIRouter(prefix="/templates", tags=["模板引擎"])


@router.get("", response_model=Page[TemplateOut], summary="模板列表")
def list_templates(
    search: Optional[str] = None, status: Optional[str] = None,
    page: int = 1, page_size: int = 20,
    db: Session = Depends(get_db), user=Depends(get_current_user),
    paging=Depends(get_pagination),
):
    from app.models.template import Template
    q = select(Template)
    if search:
        q = q.where(or_(Template.template_name.like(f"%{search}%"),
                        Template.template_code.like(f"%{search}%")))
    if status:
        q = q.where(Template.status == status)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.order_by(Template.created_at.desc()).offset((page-1)*page_size).limit(page_size)).scalars().all()
    return Page(items=[TemplateOut.model_validate(t) for t in rows], total=total,
                page=page, page_size=page_size, pages=(total+page_size-1)//page_size)


@router.get("/{template_id}", summary="模板详情（含版本）")
def get_template(template_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.models.template import Template, TemplateVersion
    from app.core.errors import err
    t = db.get(Template, template_id)
    if not t:
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    versions = db.execute(select(TemplateVersion).where(TemplateVersion.template_id == t.id)
                          .order_by(TemplateVersion.version.desc())).scalars().all()
    return {"template": TemplateOut.model_validate(t),
            "versions": [TemplateVersionOut.model_validate(v) for v in versions]}


@router.post("", response_model=TemplateOut, status_code=201, summary="创建模板（管理员）")
def create_template(payload: TemplateCreate, request: Request, db: Session = Depends(get_db),
                    admin=Depends(require_system_admin)):
    tpl, _ = template_service.create_template(db, payload, admin.id)
    record_audit(db, request, "template.create", "template", tpl.id,
                 summary={"code": tpl.template_code, "name": tpl.template_name})
    db.commit()
    return TemplateOut.model_validate(tpl)


@router.post("/validate", response_model=ValidationResult, summary="校验模板结构（不落库）")
def validate_template(payload: TemplateCreate, db: Session = Depends(get_db),
                      user=Depends(get_current_user)):
    return template_service.validate_template(payload.field_schema, payload.table_layout,
                                              payload.validation_rules, payload.print_config)


@router.post("/{template_id}/validate", response_model=ValidationResult, summary="校验指定模板数据")
def validate_template_data(template_id: str, payload: VersionCreate,
                           db: Session = Depends(get_db), user=Depends(get_current_user)):
    return template_service.validate_template(payload.field_schema, payload.table_layout,
                                              payload.validation_rules, payload.print_config)


@router.post("/{template_id}/versions", response_model=TemplateVersionOut, status_code=201, summary="发布模板新版本")
def create_version(template_id: str, payload: VersionCreate, request: Request,
                   db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    from app.models.template import Template
    from app.core.errors import err
    tpl = db.get(Template, template_id)
    if not tpl:
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    ver = template_service.create_version(db, tpl, payload, admin.id)
    record_audit(db, request, "template.version_create", "template", tpl.id,
                 summary={"version": ver.version, "summary": payload.change_summary})
    db.commit()
    return TemplateVersionOut.model_validate(ver)


@router.post("/{template_id}/publish", response_model=TemplateVersionOut, summary="发布指定版本")
def publish_version(template_id: str, version_id: str, request: Request,
                    db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    from app.models.template import Template, TemplateVersion
    from app.core.errors import err
    tpl = db.get(Template, template_id)
    ver = db.get(TemplateVersion, version_id)
    if not tpl or not ver or ver.template_id != tpl.id:
        err(404, "VERSION_NOT_FOUND", "模板版本不存在")
    ver = template_service.publish_version(db, tpl, ver)
    record_audit(db, request, "template.publish", "template", tpl.id,
                 summary={"version": ver.version})
    db.commit()
    return TemplateVersionOut.model_validate(ver)


@router.get("/{template_id}/versions", response_model=list[TemplateVersionOut], summary="模板版本列表")
def list_versions(template_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.models.template import TemplateVersion
    from app.core.errors import err
    from sqlalchemy import select
    from app.models.template import Template
    t = db.get(Template, template_id)
    if not t:
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    rows = db.execute(select(TemplateVersion).where(TemplateVersion.template_id == template_id)
                      .order_by(TemplateVersion.version.desc())).scalars().all()
    return [TemplateVersionOut.model_validate(v) for v in rows]
