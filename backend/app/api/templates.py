from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.database import get_db
from app.core.deps import get_current_user, get_pagination, require_system_admin
from app.core.errors import err
from app.models.template import Template, TemplateVersion
from app.schemas.common import Page
from app.schemas.template import (
    TemplateCreate, TemplateMetadataIn, TemplateOut, TemplateStatusIn, TemplateVersionOut,
    ValidationResult, VersionCreate,
)
from app.services import template_service

router = APIRouter(prefix="/templates", tags=["模板引擎"])

SORT_FIELDS = {
    "updated_at": Template.updated_at,
    "created_at": Template.created_at,
    "name": Template.template_name,
    "code": Template.template_code,
    "version": Template.current_version,
}


def _visible_query(user):
    q = select(Template)
    if user.role != "system_admin":
        q = q.where(or_(Template.visibility == "public", Template.created_by == user.id))
    return q


@router.get("", response_model=Page[TemplateOut], summary="模板列表")
def list_templates(
    search: Optional[str] = None, status: Optional[str] = None,
    category: Optional[str] = None, professional_type: Optional[str] = None,
    region: Optional[str] = None, standard_version: Optional[str] = None,
    document_type: Optional[str] = None, project_type: Optional[str] = None,
    tag: Optional[str] = None, stage: Optional[str] = None,
    document_category: Optional[str] = None,
    effective_only: bool = False, sort: str = "updated_at", order: str = "desc",
    page: int = 1, page_size: int = 20,
    db: Session = Depends(get_db), user=Depends(get_current_user),
):
    q = _visible_query(user)
    if search:
        term = f"%{search}%"
        q = q.where(or_(
            Template.template_name.like(term), Template.template_code.like(term),
            Template.keywords.like(term), Template.standard_code.like(term),
            Template.standard_name.like(term),
        ))
    if status:
        q = q.where(Template.status == ("published" if status == "active" else status))
    if category:
        q = q.where(Template.category == category)
    if professional_type:
        q = q.where(Template.professional_type == professional_type)
    if region:
        q = q.where(Template.applicable_region == region)
    if standard_version:
        q = q.where(Template.standard_version == standard_version)
    if document_type:
        q = q.where(Template.document_type == document_type)
    if project_type:
        q = q.where(Template.project_type == project_type)
    if tag:
        q = q.where(Template.tags.like(f"%{tag}%"))
    if stage:
        q = q.where(Template.stages.like(f"%{stage}%"))
    if document_category:
        q = q.where(Template.document_category == document_category)
    if effective_only:
        today = date.today()
        q = q.where(Template.status == "published")
        q = q.where(or_(Template.standard_effective_date.is_(None), Template.standard_effective_date <= today))
        q = q.where(or_(Template.standard_expiry_date.is_(None), Template.standard_expiry_date >= today))
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    column = SORT_FIELDS.get(sort, Template.updated_at)
    q = q.order_by(column.desc() if order != "asc" else column.asc())
    rows = db.execute(q.offset((page - 1) * page_size).limit(page_size)).scalars().all()
    return Page(items=[TemplateOut.model_validate(t) for t in rows], total=total,
                page=page, page_size=page_size, pages=(total + page_size - 1) // page_size)


@router.get("/meta", summary="模板筛选元数据")
def template_meta(db: Session = Depends(get_db), user=Depends(get_current_user)):
    q = _visible_query(user)
    rows = db.execute(q).scalars().all()

    def distinct(attr):
        return sorted({getattr(r, attr) for r in rows if getattr(r, attr)})

    return {
        "categories": distinct("category"),
        "professional_types": distinct("professional_type"),
        "regions": distinct("applicable_region"),
        "standard_versions": distinct("standard_version"),
        "document_types": distinct("document_type"),
        "project_types": distinct("project_type"),
        "tags": sorted({t.strip() for r in rows for t in (r.tags or "").split(",") if t.strip()}),
        "stages": sorted({t.strip() for r in rows for t in (r.stages or "").split(",") if t.strip()}),
        "document_categories": distinct("document_category"),
        "statuses": ["draft", "review", "published", "deprecated", "disabled"],
    }


@router.patch("/{template_id}/metadata", response_model=TemplateOut, summary="更新模板中心元数据")
def update_template_metadata(template_id: str, payload: TemplateMetadataIn, request: Request,
                             db: Session = Depends(get_db), user=Depends(get_current_user)):
    tpl = db.get(Template, template_id)
    if not tpl or not template_service.can_view_template(tpl, user, db):
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    if user.role != "system_admin" and tpl.created_by != user.id:
        err(403, "FORBIDDEN", "只能修改自己创建的模板元数据")
    changed = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
    if not changed:
        err(422, "NOTHING_TO_UPDATE", "没有需要更新的字段")
    for key, value in changed.items():
        setattr(tpl, key, value)
    db.add(tpl)
    record_audit(db, request, "template.metadata_update", "template", tpl.id,
                 summary={"changed": sorted(changed)})
    db.commit()
    db.refresh(tpl)
    return TemplateOut.model_validate(tpl)


@router.get("/{template_id}", summary="模板详情（含版本）")
def get_template(template_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    t = db.get(Template, template_id)
    if not t or not template_service.can_view_template(t, user, db):
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    versions = db.execute(select(TemplateVersion).where(TemplateVersion.template_id == t.id)
                          .order_by(TemplateVersion.version.desc())).scalars().all()
    return {"template": TemplateOut.model_validate(t),
            "versions": [TemplateVersionOut.model_validate(v) for v in versions]}


@router.post("", response_model=TemplateOut, status_code=201, summary="创建模板（管理员公开模板 / 作者私有模板）")
def create_template(payload: TemplateCreate, request: Request, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    if user.role != "system_admin":
        # 普通作者只能创建私有草稿；公开模板与直接发布保留给系统管理员。
        if payload.visibility != "private" or payload.publish:
            err(403, "ADMIN_REQUIRED", "普通作者只能创建私有草稿模板")
    tpl, _ = template_service.create_template(db, payload, user.id)
    record_audit(db, request, "template.create", "template", tpl.id,
                 summary={"code": tpl.template_code, "name": tpl.template_name,
                          "status": tpl.status, "author": user.id})
    db.commit()
    return TemplateOut.model_validate(tpl)


@router.post("/validate", response_model=ValidationResult, summary="校验模板结构（不落库）")
def validate_template(payload: TemplateCreate, db: Session = Depends(get_db),
                      user=Depends(get_current_user)):
    return template_service.validate_template(payload.field_schema, payload.table_layout,
                                              payload.validation_rules, payload.print_config,
                                              payload.formulas)


@router.post("/{template_id}/validate", response_model=ValidationResult, summary="校验指定模板数据")
def validate_template_data(template_id: str, payload: VersionCreate,
                           db: Session = Depends(get_db), user=Depends(get_current_user)):
    tpl = db.get(Template, template_id)
    if not tpl or not template_service.can_view_template(tpl, user, db):
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    return template_service.validate_template(payload.field_schema, payload.table_layout,
                                              payload.validation_rules, payload.print_config,
                                              payload.formulas)


@router.post("/{template_id}/versions", response_model=TemplateVersionOut, status_code=201, summary="创建模板新版本")
def create_version(template_id: str, payload: VersionCreate, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    tpl = db.get(Template, template_id)
    if not tpl or not template_service.can_view_template(tpl, user, db):
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    ver = template_service.create_version(db, tpl, payload, user.id, user)
    record_audit(db, request, "template.version_create", "template", tpl.id,
                 summary={"version": ver.version, "summary": payload.change_summary,
                          "published": ver.status in template_service.PUBLISHED_STATES})
    db.commit()
    return TemplateVersionOut.model_validate(ver)


@router.post("/{template_id}/publish", response_model=TemplateVersionOut, summary="发布指定版本（需审批或管理员授权）")
def publish_version(template_id: str, version_id: str, request: Request,
                    force: bool = False, reason: str = "",
                    db: Session = Depends(get_db), user=Depends(get_current_user)):
    tpl = db.get(Template, template_id)
    ver = db.get(TemplateVersion, version_id)
    if not tpl or not ver or ver.template_id != tpl.id:
        err(404, "VERSION_NOT_FOUND", "模板版本不存在")
    if not template_service.can_view_template(tpl, user, db):
        err(403, "TEMPLATE_FORBIDDEN", "无权发布该模板")
    if not force and user.role != "system_admin" and tpl.created_by != user.id:
        err(403, "TEMPLATE_FORBIDDEN", "仅模板作者或系统管理员可发布")
    if force and not reason.strip():
        err(422, "FORCE_REASON_REQUIRED", "强制发布必须填写原因")
    ver = template_service.publish_version(db, tpl, ver, user, force=force, reason=reason)
    record_audit(db, request, "template.publish", "template", tpl.id,
                 summary={"version": ver.version, "force": force, "reason": reason,
                          "review_id": tpl.approved_review_id})
    db.commit()
    return TemplateVersionOut.model_validate(ver)


@router.patch("/{template_id}/status", response_model=TemplateOut, summary="变更模板生命周期状态")
def change_status(template_id: str, payload: TemplateStatusIn, request: Request,
                  db: Session = Depends(get_db), admin=Depends(require_system_admin)):
    tpl = db.get(Template, template_id)
    if not tpl:
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    old = tpl.status
    tpl = template_service.change_status(db, tpl, payload.status, payload.reason, admin.id)
    record_audit(db, request, "template.status_change", "template", tpl.id,
                 summary={"from": old, "to": tpl.status, "reason": payload.reason})
    db.commit()
    return TemplateOut.model_validate(tpl)


@router.get("/{template_id}/versions", response_model=list[TemplateVersionOut], summary="模板版本列表")
def list_versions(template_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    t = db.get(Template, template_id)
    if not t or not template_service.can_view_template(t, user, db):
        err(404, "TEMPLATE_NOT_FOUND", "模板不存在")
    rows = db.execute(select(TemplateVersion).where(TemplateVersion.template_id == template_id)
                      .order_by(TemplateVersion.version.desc())).scalars().all()
    return [TemplateVersionOut.model_validate(v) for v in rows]
