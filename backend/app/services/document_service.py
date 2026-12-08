import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.errors import err
from app.models.document import (
    Document, DocumentCategory, DocumentData, DocumentRelation, DocumentVersion,
)
from app.models.project import Project
from app.models.structure import StructureNode
from app.models.template import Template, TemplateVersion
from app.schemas.document import (
    CategoryIn, CopyIn, DocumentCreate, DocumentSaveIn, MoveIn, ValidateOut, ValidationIssue,
)
from app.services.formula_service import (
    evaluate_formulas, normalize_formulas, validate_formulas,
)
from app.services.formula_graph import (
    canonical_json, changed_cell_refs, evaluate_formulas_incremental, formula_context,
)
from app.services.permission import check_project_writable
from app.services import organization_service
from app.services.rule_service import validate_document_data
from app.services.table_layout_service import rc_to_ref, ref_to_rc, resolve_and_validate, resolve_layout
from app.services.template_service import PUBLISHED_STATES

AUTOFILL_SOURCES = {
    "project.name": "name",
    "project.code": "code",
    "project.build_unit": "build_unit",
    "project.construction_unit": "construction_unit",
    "project.supervision_unit": "supervision_unit",
    "project.design_unit": "design_unit",
    "project.survey_unit": "survey_unit",
    "project.address": "address",
    "project.project_manager": "project_manager",
    "project.start_date": "start_date",
    "project.planned_end_date": "planned_end_date",
}

# v2.0 P3：计划/工序上下文自动填充白名单。只允许“事实性”字段，
# 严禁自动写入施工日期、检测结果、验收结论、签名签章。
AUTOFILL_EXTRA_KEYS = {
    "plan.category_code",
    "plan.category_name",
    "plan.location_name",
    "plan.code",
    "plan.due_date",
    "process.name",
    "process.stage",
}


def project_info(project: Project, node: Optional[StructureNode] = None) -> dict:
    info = {
        "name": project.name, "code": project.code,
        "build_unit": project.build_unit, "construction_unit": project.construction_unit,
        "supervision_unit": project.supervision_unit, "design_unit": project.design_unit,
        "survey_unit": project.survey_unit, "address": project.address,
        "project_type": project.project_type, "structure_type": project.structure_type,
        "building_area": project.building_area, "floors": project.floors,
        "start_date": project.start_date, "planned_end_date": project.planned_end_date,
        "project_manager": project.project_manager,
        "unit_name": "", "part": "",
    }
    if node:
        if node.node_type == "unit":
            info["unit_name"] = node.name
        else:
            info["part"] = node.name
    else:
        first = None
        # 调用方若有节点则传入；此处不额外查询以避免 N+1
        info["_node_hint"] = "" if first is None else first
    return info


def compute_autofill(project: Project, node: Optional[StructureNode], ver: TemplateVersion,
                     extra: Optional[dict] = None) -> dict:
    info = project_info(project, node)
    extra = {k: v for k, v in (extra or {}).items() if k in AUTOFILL_EXTRA_KEYS}
    result: dict = {}
    for f in ver.field_schema.get("fields", []) or []:
        if not isinstance(f, dict):
            continue
        src = f.get("autoFill")
        name = f.get("name") or f.get("key")
        if not name:
            continue
        if isinstance(src, str) and src in AUTOFILL_EXTRA_KEYS and src in extra:
            result[name] = extra[src]
        elif isinstance(src, str) and src in AUTOFILL_SOURCES:
            result[name] = info[AUTOFILL_SOURCES[src]]
        elif src == "structure.unit_name":
            result[name] = info["unit_name"]
        elif src == "structure.part":
            result[name] = info["part"]
        elif src == "structure.name" and node:
            result[name] = node.name
        elif f.get("type") == "autofill" and name in info:
            result[name] = info[name]
    return result


def resolve_formulas(ver: TemplateVersion, data: dict) -> tuple[dict[str, str], list[str]]:
    """模板公式 + 资料级公式覆盖。资料中值为 null 表示停用模板公式。"""
    merged: dict = dict(ver.formulas or {})
    overrides = (data or {}).get("__formulas") or {}
    if isinstance(overrides, dict):
        for ref, value in overrides.items():
            if value in (None, ""):
                merged.pop(str(ref).upper(), None)
            else:
                merged[str(ref).upper()] = value
    try:
        normalized = normalize_formulas(merged)
    except Exception as exc:
        return {}, [getattr(exc, "message", str(exc))]
    return normalized, []


def compute_formula_state(ver: TemplateVersion, data: dict, cells: dict,
                          layout: dict | None = None) -> tuple[dict, dict, dict]:
    formulas, formula_errors = resolve_formulas(ver, data)
    if formula_errors:
        return formulas, {}, {"__formula__": {"code": "FORMULA_INVALID", "message": formula_errors[0]}}
    lay = layout or resolve_layout(ver.table_layout, data)
    results, errors = evaluate_formulas(cells or {}, formulas, lay["rows"], lay["cols"])
    return formulas, results, errors


def compute_formula_state_incremental(
    ver: TemplateVersion,
    data: dict,
    cells: dict,
    layout: dict,
    *,
    previous_results: dict | None = None,
    previous_errors: dict | None = None,
    previous_context: str = "",
    dirty_refs: set[str] | None = None,
    force_full: bool = False,
) -> tuple[dict, dict, dict, dict]:
    """v1.3 增量计算入口；上下文不一致时自动退化为全量。"""
    formulas, formula_errors = resolve_formulas(ver, data)
    if formula_errors:
        error = {"__formula__": {"code": "FORMULA_INVALID", "message": formula_errors[0]}}
        return formulas, {}, error, {
            "mode": "full", "context": "", "engine": "1.3.0",
            "affected": 0, "computed": 0, "reused": 0, "changed_cells": 0,
        }
    rules_context = canonical_json(ver.validation_rules or {})
    results, errors, stats = evaluate_formulas_incremental(
        cells or {}, formulas, layout["rows"], layout["cols"],
        previous_results=previous_results,
        previous_errors=previous_errors,
        previous_context=previous_context,
        template_version_id=ver.id,
        rules_context=rules_context,
        dirty_refs=dirty_refs,
        force_full=force_full,
    )
    return formulas, results, errors, stats


def _initial_data(ver: TemplateVersion, computed: dict) -> dict:
    data = dict(computed)
    for f in ver.field_schema.get("fields", []) or []:
        if isinstance(f, dict):
            name = f.get("name") or f.get("key")
            if name and name not in data and f.get("default") is not None:
                data[name] = f["default"]
            elif name and name not in data:
                data[name] = "" if f.get("type") != "dynamic_table" else []
    return data


def _ensure_category(db: Session, project_id: str, category_id: Optional[str]):
    if category_id:
        c = db.get(DocumentCategory, category_id)
        if not c or c.project_id != project_id:
            err(400, "INVALID_CATEGORY", "资料目录不属于该项目")


def create_document(db: Session, user, project: Project, data: DocumentCreate,
                    request=None, autofill_extra: Optional[dict] = None,
                    seed_data: Optional[dict] = None) -> tuple[Document, DocumentData]:
    check_project_writable(project, user)
    from app.services.billing_service import check_feature
    check_feature(db, user, "max_documents", amount=1, project_id=project.id)
    ver = db.get(TemplateVersion, data.template_version_id)
    if not ver or ver.status not in PUBLISHED_STATES:
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在或未发布")
    tpl = db.get(Template, ver.template_id)
    if not tpl or tpl.status == "disabled":
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板已停用")
    from app.services.template_service import can_view_template
    if not can_view_template(tpl, user, db):
        # 不泄露私有模板是否存在：与模板详情接口一致返回 404。
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在或未发布")
    _ensure_category(db, project.id, data.category_id)
    node = None
    if data.structure_node_id:
        node = db.get(StructureNode, data.structure_node_id)
        if not node or node.project_id != project.id:
            err(400, "INVALID_STRUCTURE_NODE", "结构节点不属于该项目")
    # 结束此前的只读快照（SQLite 无法在旧快照上升级为写锁），配额锁须是
    # 事务首个写入语句，并持有到资料 INSERT 提交。
    db.rollback()
    organization_service.check_quota(db, project.organization_id, "documents")
    computed = compute_autofill(project, node, ver, extra=autofill_extra)
    doc = Document(
        project_id=project.id, category_id=data.category_id,
        template_id=ver.template_id, template_version_id=ver.id,
        structure_node_id=data.structure_node_id, title=data.title,
        code=data.code or "", status="draft", version=1,
        created_by=user.id, updated_by=user.id,
    )
    db.add(doc)
    db.flush()
    initial_data = _initial_data(ver, computed)
    if seed_data:
        initial_data.update(seed_data)
    formulas, formula_results, formula_errors = compute_formula_state(ver, initial_data, {})
    lay = resolve_layout(ver.table_layout, initial_data)
    from app.services.formula_graph import canonical_json as _canonical
    context = formula_context(ver.id, formulas, lay["rows"], lay["cols"],
                              _canonical(ver.validation_rules or {}))
    dd = DocumentData(
        document_id=doc.id, data=initial_data,
        cells={}, computed=computed, formula_results=formula_results,
        formula_errors=formula_errors, formula_context=context,
        formula_cache={"mode": "full", "context": context, "engine": "1.3.0"},
    )
    db.add(dd)
    db.add(DocumentVersion(
        document_id=doc.id, version=1, data=dd.data, cells={}, computed=computed,
        formula_results=formula_results, formula_errors=formula_errors,
        template_version_id=ver.id, reason="创建资料", change_summary="初始版本",
        created_by=user.id,
    ))
    organization_service.record_usage(
        db, "document.create", 1, project.organization_id, project.id,
        {"template_id": ver.template_id})
    record_audit(db, request, "document.create", "document", doc.id, project.id,
                 {"title": doc.title, "template_version": ver.version})
    db.commit()
    db.refresh(doc)
    db.refresh(dd)
    return doc, dd


def get_document_detail(db: Session, doc: Document) -> dict:
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    ver = db.get(TemplateVersion, doc.template_version_id)
    tpl = db.get(Template, ver.template_id)
    project = db.get(Project, doc.project_id)
    node = db.get(StructureNode, doc.structure_node_id) if doc.structure_node_id else None
    return {
        "document": doc,
        "data": dd.data if dd else {},
        "cells": dd.cells if dd else {},
        "computed": dd.computed if dd else {},
        "formulas": resolve_formulas(ver, dd.data if dd else {})[0],
        "formula_results": dd.formula_results if dd else {},
        "formula_errors": dd.formula_errors if dd else {},
        "template": {
            "id": tpl.id, "template_code": tpl.template_code, "template_name": tpl.template_name,
            "version": ver.version, "field_schema": ver.field_schema,
            "table_layout": ver.table_layout, "validation_rules": ver.validation_rules,
            "print_config": ver.print_config, "formulas": ver.formulas or {},
            "metadata_snapshot": ver.metadata_snapshot or {},
            "schema_version": ver.schema_version,
        },
        "project_info": project_info(project, node),
    }


def _raise_save_conflict(db: Session, doc: Document, payload: DocumentSaveIn) -> None:
    from app.core import metrics
    metrics.inc("document_save_conflicts_total", {"type": "stale_version"})
    dd = db.execute(select(DocumentData).where(
        DocumentData.document_id == doc.id)).scalar_one_or_none()
    err(409, "VERSION_CONFLICT", "资料已被其他用户修改，请重新加载后再保存",
        {"conflict_type": "stale_version",
         "client_version": payload.version,
         "server_version": doc.version,
         "server_updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
         "server_updated_by": doc.updated_by,
         "server_data": dd.data if dd else {},
         "server_cells": dd.cells if dd else {}})


def save_document(db: Session, user, doc: Document, payload: DocumentSaveIn,
                  request=None) -> tuple[Document, bool]:
    from app.core import metrics
    metrics.inc("document_save_attempts_total")
    project = db.get(Project, doc.project_id)
    check_project_writable(project, user)
    # 先在无锁状态快速拒绝明显过期请求，避免为必然 409 的请求做公式计算。
    # 只拒绝 payload.version < 已读版本；payload 更新时交给锁内二次校验，
    # 避免调用方 doc 对象略旧导致的假冲突。
    if payload.version < doc.version:
        _raise_save_conflict(db, doc, payload)

    ver = db.get(TemplateVersion, doc.template_version_id)
    node = db.get(StructureNode, doc.structure_node_id) if doc.structure_node_id else None
    computed = compute_autofill(project, node, ver)
    # 资料级结构覆盖必须先通过布局校验，防止越界/重叠/非法类型进入历史版本
    layout, layout_errors = resolve_and_validate(ver.table_layout, payload.data)
    if layout_errors:
        err(422, "INVALID_LAYOUT", "表格布局校验失败", layout_errors)
    formulas, formula_errors = resolve_formulas(ver, payload.data)
    _, structural_errors = validate_formulas(formulas, layout["rows"], layout["cols"])
    if structural_errors:
        err(422, "INVALID_FORMULA", "公式结构校验失败", structural_errors)
    merged = dict(payload.data)
    for name, value in computed.items():
        merged[name] = value  # 自动填充字段以服务端项目信息为准
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    if not dd:
        dd = DocumentData(document_id=doc.id)
    # 公式/校验在锁外完成：大表格计算不再长时间持有行锁，显著降低锁竞争。
    dirty_refs = changed_cell_refs(dd.cells, payload.cells)
    formulas_changed = resolve_formulas(ver, merged)[0] != resolve_formulas(ver, dd.data or {})[0]
    _, formula_results, formula_runtime_errors, formula_stats = compute_formula_state_incremental(
        ver, merged, payload.cells, layout,
        previous_results=dd.formula_results or None,
        previous_errors=dd.formula_errors if dd.formula_errors is not None else {},
        previous_context=dd.formula_context or "",
        dirty_refs=dirty_refs,
        force_full=formulas_changed,
    )
    if payload.status == "completed":
        check = validate_document_data(ver, merged, payload.cells,
                                       formula_results, formula_runtime_errors)
        if not check.valid:
            err(422, "VALIDATION_FAILED", "资料校验未通过，不能标记完成",
                [i.model_dump() for i in check.issues])

    # 计算完成后才获取行锁并二次校验版本；锁内只做写入，缩短持锁时间。
    locked = db.execute(
        select(Document).where(Document.id == doc.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if locked is not None:
        doc = locked
    if payload.version != doc.version:
        db.rollback()
        metrics.inc("document_save_conflicts_total", {"type": "stale_version_after_compute"})
        dd_latest = db.execute(select(DocumentData).where(
            DocumentData.document_id == doc.id)).scalar_one_or_none()
        err(409, "VERSION_CONFLICT", "资料已被其他用户修改，请重新加载后再保存",
            {"conflict_type": "stale_version",
             "client_version": payload.version,
             "server_version": doc.version,
             "server_updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
             "server_updated_by": doc.updated_by,
             "server_data": dd_latest.data if dd_latest else {},
             "server_cells": dd_latest.cells if dd_latest else {}})
    dd.data, dd.cells, dd.computed = merged, payload.cells, computed
    dd.formula_results, dd.formula_errors = formula_results, formula_runtime_errors
    dd.formula_context = formula_stats.get("context", "")
    dd.formula_cache = formula_stats
    doc.version += 1
    doc.updated_by = user.id
    if payload.status:
        doc.status = payload.status
        if payload.status == "completed":
            doc.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(dd)
    db.add(doc)
    db.add(DocumentVersion(
        document_id=doc.id, version=doc.version, data=merged, cells=payload.cells,
        computed=computed, formula_results=formula_results,
        formula_errors=formula_runtime_errors,
        template_version_id=doc.template_version_id,
        reason=payload.reason, change_summary=payload.change_summary or "编辑保存",
        created_by=user.id,
    ))
    # 审核中/已通过后内容变化 → 审核结果失效（Phase 4）
    if doc.workflow_state in ("submitted", "reviewing", "approved"):
        doc.stale_review = True
        db.add(doc)
    record_audit(db, request, "document.save", "document", doc.id, doc.project_id,
                 {"version": doc.version, "reason": payload.reason})
    db.commit()
    metrics.inc("document_save_success_total")
    db.refresh(doc)
    return doc, True


def validate_document(db: Session, doc: Document) -> ValidateOut:
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    ver = db.get(TemplateVersion, doc.template_version_id)
    data = dd.data if dd else {}
    cells = dd.cells if dd else {}
    layout = resolve_layout(ver.table_layout, data)
    _, formula_results, formula_errors = compute_formula_state(ver, data, cells, layout)
    return validate_document_data(ver, data, cells, formula_results, formula_errors)


def list_versions(db: Session, doc: Document) -> list[DocumentVersion]:
    return db.execute(
        select(DocumentVersion).where(DocumentVersion.document_id == doc.id)
        .order_by(DocumentVersion.version.desc())
    ).scalars().all()


def restore_version(db: Session, user, doc: Document, version_id: str, request=None) -> Document:
    ver = db.get(DocumentVersion, version_id)
    if not ver or ver.document_id != doc.id:
        err(404, "VERSION_NOT_FOUND", "资料版本不存在")
    project = db.get(Project, doc.project_id)
    check_project_writable(project, user)
    new_v = doc.version + 1
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    if not dd:
        dd = DocumentData(document_id=doc.id)
        db.add(dd)
    dd.data, dd.cells, dd.computed = dict(ver.data), dict(ver.cells), dict(ver.computed)
    tver = db.get(TemplateVersion, ver.template_version_id)
    _, formula_results, formula_errors = compute_formula_state(
        tver, dd.data, dd.cells) if tver else ({}, {}, {})
    dd.formula_results, dd.formula_errors = formula_results, formula_errors
    doc.version = new_v
    doc.updated_by = user.id
    db.add(dd)
    db.add(doc)
    db.add(DocumentVersion(
        document_id=doc.id, version=new_v, data=dd.data, cells=dd.cells,
        computed=dd.computed, formula_results=dd.formula_results,
        formula_errors=dd.formula_errors, template_version_id=ver.template_version_id,
        reason=f"恢复历史版本 v{ver.version}", change_summary=f"从 v{ver.version} 恢复",
        created_by=user.id,
    ))
    record_audit(db, request, "document.version_restore", "document", doc.id, doc.project_id,
                 {"from_version": ver.version, "new_version": new_v})
    db.commit()
    db.refresh(doc)
    return doc


def copy_document(db: Session, user, doc: Document, data: CopyIn, request=None) -> Document:
    target_project_id = data.target_project_id or doc.project_id
    project = db.get(Project, target_project_id)
    if not project:
        err(404, "PROJECT_NOT_FOUND", "目标项目不存在")
    check_project_writable(project, user)
    from app.services.billing_service import check_feature
    check_feature(db, user, "max_documents", amount=1, project_id=project.id)
    _ensure_category(db, target_project_id, data.target_category_id)
    db.rollback()  # 结束只读快照，保证配额锁在 INSERT 前取得并持有到提交
    organization_service.check_quota(db, project.organization_id, "documents")
    node = None
    if doc.structure_node_id:
        src_node = db.get(StructureNode, doc.structure_node_id)
        if src_node and src_node.project_id == target_project_id:
            node = src_node
    src_dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    computed = compute_autofill(project, node, db.get(TemplateVersion, doc.template_version_id))
    new_doc = Document(
        project_id=target_project_id, category_id=data.target_category_id,
        template_id=doc.template_id, template_version_id=doc.template_version_id,
        structure_node_id=node.id if node else None,
        title=data.title or f"{doc.title}（副本）", code="", status="draft", version=1,
        created_by=user.id, updated_by=user.id,
    )
    db.add(new_doc)
    db.flush()
    new_data = dict(src_dd.data) if src_dd else _initial_data(db.get(TemplateVersion, doc.template_version_id), computed)
    for k, v in computed.items():
        new_data[k] = v
    src_cells = dict(src_dd.cells) if src_dd else {}
    src_ver = db.get(TemplateVersion, doc.template_version_id)
    _, f_results, f_errors = compute_formula_state(src_ver, new_data, src_cells) if src_ver else ({}, {}, {})
    db.add(DocumentData(document_id=new_doc.id, data=new_data,
                        cells=src_cells, computed=computed,
                        formula_results=f_results, formula_errors=f_errors))
    db.add(DocumentVersion(document_id=new_doc.id, version=1, data=new_data,
                           cells=src_cells, computed=computed,
                           formula_results=f_results, formula_errors=f_errors,
                           template_version_id=doc.template_version_id,
                           reason="复制资料", change_summary="由副本创建", created_by=user.id))
    db.add(DocumentRelation(from_document_id=doc.id, to_document_id=new_doc.id, relation_type="copy"))
    organization_service.record_usage(
        db, "document.create", 1, project.organization_id, target_project_id,
        {"template_id": doc.template_id, "source_document_id": doc.id, "via": "copy"})
    record_audit(db, request, "document.copy", "document", new_doc.id, target_project_id,
                 {"source": doc.id})
    db.commit()
    db.refresh(new_doc)
    return new_doc


def move_document(db: Session, user, doc: Document, data: MoveIn, request=None) -> Document:
    project = db.get(Project, doc.project_id)
    check_project_writable(project, user)
    if data.category_id is not None:
        _ensure_category(db, doc.project_id, data.category_id)
        doc.category_id = data.category_id
    if data.structure_node_id is not None:
        node = db.get(StructureNode, data.structure_node_id)
        if not node or node.project_id != doc.project_id:
            err(400, "INVALID_STRUCTURE_NODE", "结构节点不属于该项目")
        doc.structure_node_id = data.structure_node_id
    db.add(doc)
    record_audit(db, request, "document.move", "document", doc.id, doc.project_id,
                 {"category_id": data.category_id, "structure_node_id": data.structure_node_id})
    db.commit()
    db.refresh(doc)
    return doc


def delete_document(db: Session, user, doc: Document, request=None) -> None:
    project = db.get(Project, doc.project_id)
    check_project_writable(project, user)
    blocking = db.execute(
        select(func.count(DocumentRelation.id)).where(
            DocumentRelation.to_document_id == doc.id,
            DocumentRelation.required.is_(True),
        )
    ).scalar_one()
    if blocking:
        err(409, "DOCUMENT_RELATION_REQUIRED",
            f"该资料被 {blocking} 条必填关联引用，请先解除关联或作废引用资料")
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    record_audit(db, request, "document.delete", "document", doc.id, doc.project_id,
                 {"title": doc.title, "version": doc.version,
                  "data_snapshot": dd.data if dd else {}})
    db.delete(doc)
    db.commit()


def build_category_tree(db: Session, project_id: str) -> list[dict]:
    cats = db.execute(
        select(DocumentCategory).where(DocumentCategory.project_id == project_id)
        .order_by(DocumentCategory.sort_order, DocumentCategory.created_at)
    ).scalars().all()
    counts = dict(db.execute(
        select(DocumentCategory.id, func.count(Document.id))
        .join(Document, Document.category_id == DocumentCategory.id, isouter=True)
        .where(DocumentCategory.project_id == project_id)
        .group_by(DocumentCategory.id)
    ).all())
    nodes = {c.id: {
        "id": c.id, "project_id": c.project_id, "parent_id": c.parent_id,
        "name": c.name, "code": c.code, "sort_order": c.sort_order,
        "catalog_node_code": c.catalog_node_code or "",
        "required_qty": c.required_qty,
        "default_template_code": c.default_template_code or "",
        "standard_clause_refs": c.standard_clause_refs or [],
        "document_count": counts.get(c.id, 0), "children": [],
    } for c in cats}
    roots = []
    for c in cats:
        node = nodes[c.id]
        if c.parent_id and c.parent_id in nodes:
            nodes[c.parent_id]["children"].append(node)
        else:
            roots.append(node)
    return roots


def build_structure_tree(db: Session, project_id: str, doc_counts: dict | None = None) -> list[dict]:
    nodes = db.execute(
        select(StructureNode).where(StructureNode.project_id == project_id)
        .order_by(StructureNode.sort_order, StructureNode.created_at)
    ).scalars().all()
    result = {n.id: {
        "id": n.id, "project_id": n.project_id, "parent_id": n.parent_id,
        "name": n.name, "code": n.code, "node_type": n.node_type,
        "sort_order": n.sort_order, "remark": n.remark,
        "attributes": n.attributes or {},
        "document_count": (doc_counts or {}).get(n.id, 0), "children": [],
    } for n in nodes}
    roots = []
    for n in nodes:
        item = result[n.id]
        if n.parent_id and n.parent_id in result:
            result[n.parent_id]["children"].append(item)
        else:
            roots.append(item)
    return roots
