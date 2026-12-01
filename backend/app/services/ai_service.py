"""AI 辅助建议（可插拔、仅建议、用户确认后写入正式资料）。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.document import Document, DocumentData
from app.models.product import AiSuggestion
from app.models.project import Project
from app.models.template import TemplateVersion
from app.schemas.document import DocumentSaveIn
from app.services.billing_service import check_feature
from app.services.document_service import save_document
from app.services.permission import check_project_access

PROVIDER = "local-rules"
PROJECT_FIELD_MAP = {
    "project_name": "name", "engineering_name": "name", "project_code": "code",
    "build_unit": "build_unit", "builder_name": "build_unit",
    "construction_unit": "construction_unit", "supervision_unit": "supervision_unit",
    "design_unit": "design_unit", "survey_unit": "survey_unit",
    "address": "address", "project_manager": "project_manager",
    "start_date": "start_date", "planned_end_date": "planned_end_date",
    "building_area": "building_area", "floors": "floors",
    "project_type": "project_type", "structure_type": "structure_type",
}


def _project_value(project: Project, field: str) -> str:
    attr = PROJECT_FIELD_MAP.get(field)
    if not attr:
        return ""
    value = getattr(project, attr, None)
    if value in (None, ""):
        value = (project.basic_info or {}).get(field)
    return str(value) if value not in (None, "") else ""


def suggest(db: Session, user, project_id: str, document_id: str,
            fields: list[str] | None = None, request=None) -> list[AiSuggestion]:
    check_project_access(db, user, project_id, "editor")
    check_feature(db, user, "ai_suggestions", project_id=project_id)
    doc = db.get(Document, document_id)
    if not doc or doc.project_id != project_id:
        err(404, "DOCUMENT_NOT_FOUND", "资料不存在或不属于当前工程")
    project = db.get(Project, project_id)
    ver = db.get(TemplateVersion, doc.template_version_id) if doc.template_version_id else None
    if ver is None:
        err(422, "TEMPLATE_VERSION_UNAVAILABLE", "资料缺少模板版本，无法生成建议")
    dd = db.execute(select(DocumentData).where(
        DocumentData.document_id == doc.id)).scalar_one_or_none()
    data = (dd.data if dd else {}) or {}
    schema_fields = [f for f in (ver.field_schema or {}).get("fields", []) if isinstance(f, dict)]
    names = fields or [f.get("name") or f.get("key") for f in schema_fields
                       if not data.get(f.get("name") or f.get("key"))]
    names = [n for n in names if n][:20]
    if not names:
        err(422, "NOTHING_TO_SUGGEST", "没有需要补充的字段")
    out = []
    for name in names:
        if data.get(name):
            continue
        value = _project_value(project, name)
        source, rationale = "project_profile", "来自工程档案的对应字段"
        if not value:
            field = next((f for f in schema_fields if (f.get("name") or f.get("key")) == name), None)
            default = (field or {}).get("default")
            if default not in (None, ""):
                value, source = str(default), "template_default"
                rationale = "来自模板字段默认值"
        if not value:
            continue
        row = AiSuggestion(
            project_id=project_id, document_id=doc.id, field=name, suggestion=value,
            rationale=rationale + "；仅为建议，需人工确认后写入。",
            source=source, provider=PROVIDER, status="pending", requested_by=user.id,
        )
        db.add(row)
        out.append(row)
    if not out:
        err(422, "NOTHING_TO_SUGGEST", "没有可用的工程档案或默认值可生成建议")
    record_audit(db, request, "ai.suggest", "document", doc.id, project_id,
                 {"fields": [r.field for r in out], "provider": PROVIDER})
    db.commit()
    for row in out:
        db.refresh(row)
    return out


def list_suggestions(db: Session, user, project_id: str, document_id: str) -> list[AiSuggestion]:
    check_project_access(db, user, project_id, "viewer")
    return list(db.execute(select(AiSuggestion).where(
        AiSuggestion.project_id == project_id, AiSuggestion.document_id == document_id
    ).order_by(AiSuggestion.created_at.desc())).scalars().all())


def decide(db: Session, user, project_id: str, suggestion_id: str, accept: bool,
           value: str | None = None, reason: str = "", request=None) -> AiSuggestion:
    check_project_access(db, user, project_id, "editor")
    row = db.get(AiSuggestion, suggestion_id)
    if not row or row.project_id != project_id:
        err(404, "AI_SUGGESTION_NOT_FOUND", "AI 建议不存在")
    if row.status != "pending":
        err(409, "AI_SUGGESTION_DECIDED", "该建议已处理")
    if accept:
        final_value = (value if value is not None else row.suggestion).strip()
        if not final_value:
            err(422, "AI_SUGGESTION_EMPTY", "采纳内容不能为空")
        doc = db.get(Document, row.document_id)
        dd = db.execute(select(DocumentData).where(
            DocumentData.document_id == row.document_id)).scalar_one_or_none()
        if doc is None or dd is None:
            err(404, "DOCUMENT_NOT_FOUND", "资料不存在")
        data = dict(dd.data or {})
        data[row.field] = final_value
        save_document(db, user, doc, DocumentSaveIn(
            version=doc.version, data=data, cells=dd.cells or {},
            reason=f"采纳 AI 建议（{row.provider}）", status=doc.status), request=request)
        row.status = "accepted"
        row.applied_version = doc.version
        row.suggestion = final_value
    else:
        row.status = "rejected"
    row.decided_by = user.id
    row.decided_at = utcnow()
    db.add(row)
    record_audit(db, request, "ai.accept" if accept else "ai.reject",
                 "ai_suggestion", row.id, project_id,
                 {"field": row.field, "reason": reason[:200]})
    db.commit()
    db.refresh(row)
    return row
