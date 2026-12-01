"""模板版本升级：差异分析、映射预览与事务化迁移。

历史资料默认绑定原模板版本；迁移只在显式执行时生成新版本，预览不写业务数据。
"""
from __future__ import annotations

import copy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.document import (
    Document, DocumentData, DocumentMigration, DocumentVersion,
)
from app.models.template import Template, TemplateVersion
from app.services.formula_service import evaluate_formulas, normalize_formulas
from app.services.rule_service import validate_document_data
from app.services.table_layout_service import resolve_layout
from app.services.template_service import PUBLISHED_STATES, can_view_template


TEXT_TYPES = {"text", "textarea", "autofill", "readonly", "signature"}
NUMERIC_TYPES = {"number", "integer", "decimal"}
MULTI_TYPES = {"multiselect", "dynamic_table"}


def _fields(ver: TemplateVersion) -> dict[str, dict]:
    return {f.get("name"): f for f in (ver.field_schema or {}).get("fields", [])
            if isinstance(f, dict) and f.get("name")}


def _layout_summary(layout: dict) -> dict:
    return {
        "rows": layout.get("rows"),
        "cols": layout.get("cols"),
        "header_rows": layout.get("headerRows", 0),
        "merges": [dict(m) for m in layout.get("merges", []) or []],
        "cell_types": sorted((layout.get("cellTypes") or {}).keys()),
    }


def _layout_diff(source: dict, target: dict) -> dict:
    s_merges = {tuple(sorted(m.items())) for m in source.get("merges", []) or []}
    t_merges = {tuple(sorted(m.items())) for m in target.get("merges", []) or []}
    return {
        "rows_changed": source.get("rows") != target.get("rows"),
        "cols_changed": source.get("cols") != target.get("cols"),
        "source": _layout_summary(source),
        "target": _layout_summary(target),
        "added_merges": [dict(m) for m in target.get("merges", []) or []
                         if tuple(sorted(m.items())) not in s_merges],
        "removed_merges": [dict(m) for m in source.get("merges", []) or []
                           if tuple(sorted(m.items())) not in t_merges],
        "cell_type_changed": (source.get("cellTypes") or {}) != (target.get("cellTypes") or {}),
    }


def _rules_diff(source: TemplateVersion, target: TemplateVersion) -> dict:
    return {
        "validation_changed": (source.validation_rules or {}) != (target.validation_rules or {}),
        "formulas_changed": (source.formulas or {}) != (target.formulas or {}),
        "source_formula_count": len(source.formulas or {}),
        "target_formula_count": len(target.formulas or {}),
    }


def _normalise_mapping(mapping: dict | None) -> tuple[dict[str, dict], str, bool, bool, list[str]]:
    """返回 source->target 映射、布局模式、是否允许未映射、是否已确认、结构错误。"""
    mapping = mapping or {}
    entries: dict[str, dict] = {}
    errors: list[str] = []
    raw = mapping.get("field_mappings")
    if raw is None and isinstance(mapping.get("fields"), dict):
        raw = [{"source": k, "target": v} for k, v in mapping["fields"].items()]
    if raw is not None and not isinstance(raw, list):
        errors.append("field_mappings 必须为数组")
        raw = []
    for item in raw or []:
        if not isinstance(item, dict) or not item.get("source"):
            errors.append("字段映射项缺少 source")
            continue
        source = str(item["source"])
        if source in entries:
            errors.append(f"字段 {source} 重复映射")
            continue
        entries[source] = item
    layout = str(mapping.get("layout", "target"))
    if layout not in {"target", "preserve"}:
        errors.append("layout 只能为 target 或 preserve")
    return (entries, layout, bool(mapping.get("allow_unmapped", False)),
            bool(mapping.get("confirm_all", False)), errors)


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def _convert(value: Any, field: dict, force_type: str | None = None) -> Any:
    if _empty(value):
        return copy.deepcopy(field.get("default"))
    ftype = force_type or field.get("type", "text")
    if ftype == "string":
        ftype = "text"
    if ftype in TEXT_TYPES:
        if isinstance(value, (dict, list)):
            raise ValueError("不能转换为文本")
        return str(value)
    if ftype in NUMERIC_TYPES:
        if isinstance(value, bool):
            raise ValueError("布尔值不能作为数值")
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError):
            raise ValueError(f"无法转换为数值：{value}")
        if not number.is_finite():
            raise ValueError("数值不能为 NaN/Infinity")
        if ftype == "integer":
            if number != number.to_integral_value():
                raise ValueError(f"不是整数：{value}")
            return int(number)
        return int(number) if ftype == "number" and number == number.to_integral_value() else float(number)
    if ftype == "date":
        if isinstance(value, (date, datetime)):
            return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
        text = str(value)
        try:
            return datetime.strptime(text[:10], "%Y-%m-%d").date().isoformat()
        except ValueError:
            raise ValueError(f"日期格式必须为 YYYY-MM-DD：{value}")
    if ftype == "checkbox":
        if isinstance(value, bool):
            return value
        return str(value).lower() in {"1", "true", "yes", "on"}
    if ftype in MULTI_TYPES:
        if not isinstance(value, list):
            raise ValueError("该字段需要数组值")
        return copy.deepcopy(value)
    if ftype == "select":
        options = field.get("options") or []
        allowed = _option_values(options)
        if allowed and isinstance(value, list):
            bad = [v for v in value if str(v) not in allowed]
            if bad:
                raise ValueError(f"不在下拉选项中：{bad}")
            return value
        if allowed and str(value) not in allowed:
            raise ValueError(f"不在下拉选项中：{value}")
        return value
    return value


def _option_values(options: list) -> set[str]:
    out = set()
    for opt in options:
        if isinstance(opt, dict):
            out.add(str(opt.get("value", opt.get("label", ""))))
        else:
            out.add(str(opt))
    return out


def _mapping_entry(entries: dict[str, dict], source: str, target: str | None) -> dict:
    entry = entries.get(source, {})
    return {
        "source": source,
        "target": target,
        "type": entry.get("type", ""),
        "default": entry.get("default"),
        "drop": bool(entry.get("drop", False)),
        "requires_confirmation": bool(entry.get("requires_confirmation", False)),
    }


def analyze(doc: Document, source_ver: TemplateVersion, target_ver: TemplateVersion,
            data: dict, cells: dict, mapping: dict | None) -> dict:
    entries, layout_mode, allow_unmapped, confirm_all, errors = _normalise_mapping(mapping)
    source_fields, target_fields = _fields(source_ver), _fields(target_ver)
    field_mappings: list[dict] = []
    added: list[str] = []
    removed: list[str] = []
    changed: list[dict] = []
    mapped_targets: set[str] = set()
    required_confirm: list[str] = []
    converted: dict[str, Any] = {}
    conflicts: list[dict] = []

    for name, field in source_fields.items():
        entry = entries.get(name)
        if entry and entry.get("drop"):
            field_mappings.append(_mapping_entry(entries, name, None))
            if not _empty(data.get(name)) and not entry.get("confirm_all_checked"):
                conflicts.append({"field": name, "type": "drop_non_empty",
                                  "message": "非空字段被显式丢弃", "value": data.get(name)})
            continue
        target_name = (entry or {}).get("target") or (name if name in target_fields else None)
        if not target_name:
            removed.append(name)
            if not _empty(data.get(name)):
                conflicts.append({"field": name, "type": "unmapped",
                                  "message": "字段在目标模板中不存在且未映射", "value": data.get(name)})
            continue
        if target_name not in target_fields:
            errors.append(f"映射目标 {target_name} 不存在")
            continue
        if target_name in mapped_targets:
            errors.append(f"多个源字段映射到 {target_name}")
        mapped_targets.add(target_name)
        entry_info = _mapping_entry(entries, name, target_name)
        if entry_info["requires_confirmation"]:
            required_confirm.append(name)
        try:
            converted[target_name] = _convert(data.get(name), target_fields[target_name],
                                                 entry_info["type"] or None)
        except ValueError as exc:
            conflicts.append({"field": name, "target": target_name, "type": "conversion_error",
                              "message": str(exc), "value": data.get(name)})
        if name != target_name:
            changed.append({"source": name, "target": target_name, "kind": "renamed"})
        if source_fields[name].get("type") != target_fields[target_name].get("type"):
            changed.append({"source": name, "target": target_name, "kind": "type_changed",
                            "from": source_fields[name].get("type"),
                            "to": target_fields[target_name].get("type")})
        field_mappings.append(entry_info)

    for name, field in target_fields.items():
        if name in mapped_targets:
            continue
        added.append(name)
        entry = next((e for s, e in entries.items() if e.get("target") == name), None)
        default = (entry or {}).get("default", field.get("default"))
        try:
            converted[name] = _convert(default, field)
        except ValueError as exc:
            errors.append(f"新增字段 {name} 默认值无效：{exc}")
        if entry:
            field_mappings.append({"source": entry.get("source"), "target": name,
                                   "type": entry.get("type", ""), "default": default,
                                   "drop": False,
                                   "requires_confirmation": bool(entry.get("requires_confirmation"))})

    # 文档中目标模板不认识的额外键，不能静默丢失。
    unmapped_data = []
    for key, value in (data or {}).items():
        if key.startswith("__") or key in source_fields or key in target_fields:
            continue
        unmapped_data.append({"field": key, "value": value})
        if not allow_unmapped and not _empty(value):
            conflicts.append({"field": key, "type": "unmapped_data",
                              "message": "资料包含模板外字段；需映射或设置 allow_unmapped",
                              "value": value})

    source_layout = resolve_layout(source_ver.table_layout, data or {})
    target_data = {k: v for k, v in converted.items()}
    target_layout = resolve_layout(target_ver.table_layout, target_data)
    layout_diff = _layout_diff(source_layout, target_layout)

    preview_cells = {}
    lost_cells = []
    if layout_mode == "preserve":
        preserve = {k: source_layout.get(k) for k in
                    ("rows", "cols", "headerRows", "rowHeights", "colWidths",
                     "merges", "styles", "cellTypes", "repeatHeader",
                     "showPageNumbers", "showTotalPages", "footer") if k in source_layout}
        target_data["__layout"] = copy.deepcopy(preserve)
        target_data["__merges"] = copy.deepcopy(source_layout.get("merges", []))
        preview_cells = copy.deepcopy(cells or {})
    else:
        from app.services.table_layout_service import ref_to_rc
        for ref, value in (cells or {}).items():
            try:
                r, c = ref_to_rc(ref)
            except Exception:
                lost_cells.append({"ref": ref, "reason": "非法坐标"})
                continue
            if r >= target_layout["rows"] or c >= target_layout["cols"]:
                lost_cells.append({"ref": ref, "reason": "超出目标表格范围"})
            else:
                preview_cells[ref] = copy.deepcopy(value)

    # 资料级公式与旧布局不迁移到目标模板；统一使用目标模板公式。
    if (data or {}).get("__formulas"):
        conflicts.append({"field": "__formulas", "type": "formula_reset",
                          "message": "资料级公式不迁移，将使用目标模板公式"})

    if layout_mode == "preserve" and lost_cells:
        conflicts.append({"field": "__layout", "type": "layout_preserve",
                          "message": "保留原布局，目标模板规则可能不匹配"})

    formulas = normalize_formulas(target_ver.formulas or {})
    results, formula_errors = evaluate_formulas(
        preview_cells, formulas, target_layout["rows"], target_layout["cols"])
    check = validate_document_data(target_ver, target_data, preview_cells,
                                   results, formula_errors)
    issues = [i.model_dump() for i in check.issues]

    if not confirm_all and required_confirm:
        errors.append("存在需要人工确认的字段映射，请设置 confirm_all=true")

    allowed = not errors and not conflicts and not issues and not lost_cells if layout_mode == "target" else not errors and not conflicts and not issues
    return {
        "document_id": doc.id,
        "source_template_id": doc.template_id,
        "source_template_version_id": source_ver.id,
        "source_version": source_ver.version,
        "target_template_id": target_ver.template_id,
        "target_template_version_id": target_ver.id,
        "target_version": target_ver.version,
        "source_data_version": doc.version,
        "layout_mode": layout_mode,
        "field_mappings": field_mappings,
        "added_fields": added,
        "removed_fields": removed,
        "changed_fields": changed,
        "layout": layout_diff,
        "rules": _rules_diff(source_ver, target_ver),
        "unmapped_data": unmapped_data,
        "conflicts": conflicts,
        "errors": errors,
        "validation": {"valid": check.valid, "issues": issues,
                       "error_count": check.error_count,
                       "warning_count": check.warning_count},
        "lost_cells": lost_cells,
        "data_preview": target_data,
        "cells_preview_count": len(preview_cells),
        "can_migrate": allowed,
    }


def _load_target(db: Session, user, target_version_id: str) -> tuple[TemplateVersion, Template]:
    target = db.get(TemplateVersion, target_version_id)
    if not target or target.status not in PUBLISHED_STATES:
        err(404, "TARGET_VERSION_UNAVAILABLE", "目标模板版本未发布")
    template = db.get(Template, target.template_id)
    if not template or not can_view_template(template, user):
        err(403, "TEMPLATE_FORBIDDEN", "无权使用目标模板")
    if template.status in {"disabled", "deprecated"}:
        err(409, "TEMPLATE_NOT_AVAILABLE", "目标模板已停用或废止，不能迁移")
    return target, template


def _eligibility(db: Session, doc: Document, source: TemplateVersion,
                 target: TemplateVersion) -> dict:
    from app.models.project import Project
    project = db.get(Project, doc.project_id)
    source_tpl = db.get(Template, source.template_id)
    target_tpl = db.get(Template, target.template_id)
    warnings: list[str] = []
    if (project and target_tpl and project.project_type and target_tpl.project_type
            and project.project_type != target_tpl.project_type):
        warnings.append("工程类型与目标模板适用工程类型不一致，请确认迁移资格")
    if (source_tpl and target_tpl and source_tpl.document_type and target_tpl.document_type
            and source_tpl.document_type != target_tpl.document_type):
        warnings.append("资料类型发生变化，需确认目标模板业务适用范围")
    return {
        "project_type": project.project_type if project else "",
        "source_document_type": source_tpl.document_type if source_tpl else "",
        "target_document_type": target_tpl.document_type if target_tpl else "",
        "cross_template": source.template_id != target.template_id,
        "warnings": warnings,
        "eligible": True,
    }


def preview(db: Session, user, doc: Document, target_version_id: str,
            mapping: dict | None) -> dict:
    source = db.get(TemplateVersion, doc.template_version_id)
    if not source:
        err(409, "SOURCE_VERSION_MISSING", "原模板版本不存在")
    target, _ = _load_target(db, user, target_version_id)
    if target.id == source.id:
        err(400, "SAME_TEMPLATE_VERSION", "目标模板版本与当前版本相同")
    dd = db.execute(select(DocumentData).where(
        DocumentData.document_id == doc.id)).scalar_one_or_none()
    result = analyze(doc, source, target, (dd.data if dd else {}) or {},
                     (dd.cells if dd else {}) or {}, mapping)
    result["eligibility"] = _eligibility(db, doc, source, target)
    return result


def run(db: Session, user, doc: Document, target_version_id: str,
        mapping: dict | None, expected_version: int, reason: str, request=None) -> DocumentMigration:
    source = db.get(TemplateVersion, doc.template_version_id)
    if not source:
        err(409, "SOURCE_VERSION_MISSING", "原模板版本不存在")
    target, _ = _load_target(db, user, target_version_id)
    if target.id == source.id:
        err(400, "SAME_TEMPLATE_VERSION", "目标模板版本与当前版本相同")
    existing = db.execute(select(DocumentMigration).where(
        DocumentMigration.document_id == doc.id,
        DocumentMigration.source_template_version_id == source.id,
        DocumentMigration.source_data_version == expected_version,
        DocumentMigration.migration_status == "completed",
    )).scalar_one_or_none()
    if existing:
        err(409, "MIGRATION_ALREADY_APPLIED", "该资料版本已完成相同迁移")

    locked = db.execute(select(Document).where(Document.id == doc.id)
                        .with_for_update()
                        .execution_options(populate_existing=True)).scalar_one()
    if locked.version != expected_version:
        err(409, "VERSION_CONFLICT", "资料已被修改，请重新预览迁移",
            {"server_version": locked.version})
    if locked.template_version_id != source.id:
        err(409, "SOURCE_VERSION_CHANGED", "资料模板版本已变化，请重新预览")

    dd = db.execute(select(DocumentData).where(
        DocumentData.document_id == doc.id)).scalar_one_or_none()
    analysis = analyze(locked, source, target, (dd.data if dd else {}) or {},
                       (dd.cells if dd else {}) or {}, mapping)
    if not analysis["can_migrate"]:
        err(422, "MIGRATION_PREVIEW_FAILED", "迁移预览未通过，不能执行迁移", analysis)

    new_data = analysis["data_preview"]
    new_cells = {}
    layout = resolve_layout(target.table_layout, new_data or {})
    if analysis["layout_mode"] == "preserve":
        new_cells = copy.deepcopy(dd.cells if dd else {})
    else:
        from app.services.table_layout_service import ref_to_rc
        for ref, value in (dd.cells if dd else {}).items():
            r, c = ref_to_rc(ref)
            if r < layout["rows"] and c < layout["cols"]:
                new_cells[ref] = copy.deepcopy(value)

    formulas = normalize_formulas(target.formulas or {})
    results, formula_errors = evaluate_formulas(new_cells, formulas,
                                                layout["rows"], layout["cols"])
    check = validate_document_data(target, new_data, new_cells, results, formula_errors)
    issues = [i.model_dump() for i in check.issues if i.severity == "error"]
    if issues:
        db.rollback()
        err(422, "MIGRATION_VALIDATION_FAILED", "迁移后资料校验未通过", issues)

    try:
        migration = DocumentMigration(
            document_id=locked.id,
            source_template_version_id=source.id,
            target_template_version_id=target.id,
            source_data_version=locked.version,
            target_data_version=locked.version + 1,
            operator_id=user.id,
            migration_mapping=mapping or {},
            migration_status="completed",
            validation_result={"preview": analysis,
                               "validation": {"error_count": check.error_count,
                                              "warning_count": check.warning_count}},
            error_details={},
            completed_at=utcnow(),
        )
        db.add(migration)
        new_version = locked.version + 1
        locked.template_id = target.template_id
        locked.template_version_id = target.id
        locked.version = new_version
        locked.updated_by = user.id
        if dd:
            dd.data, dd.cells = new_data, new_cells
            dd.formula_results, dd.formula_errors = results, formula_errors
        else:
            db.add(DocumentData(document_id=locked.id, data=new_data, cells=new_cells,
                                computed={}, formula_results=results,
                                formula_errors=formula_errors))
        db.add(DocumentVersion(
            document_id=locked.id, version=new_version, data=new_data, cells=new_cells,
            computed=dd.computed if dd else {}, formula_results=results,
            formula_errors=formula_errors, template_version_id=target.id,
            reason=f"模板迁移：{reason}", change_summary="模板版本升级迁移",
            created_by=user.id,
        ))
        record_audit(db, request, "document.migrate", "document", locked.id,
                     locked.project_id,
                     {"source_version": source.id, "target_version": target.id,
                      "source_data_version": expected_version,
                      "target_data_version": new_version,
                      "mapping": mapping or {}, "reason": reason})
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(migration)
    return migration


def list_migrations(db: Session, doc: Document) -> list[DocumentMigration]:
    return list(db.execute(select(DocumentMigration)
                           .where(DocumentMigration.document_id == doc.id)
                           .order_by(DocumentMigration.created_at.desc())).scalars())
