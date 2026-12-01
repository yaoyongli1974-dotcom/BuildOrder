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
from app.services.permission import check_project_writable
from app.services.table_layout_service import rc_to_ref, ref_to_rc, resolve_and_validate, resolve_layout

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


def compute_autofill(project: Project, node: Optional[StructureNode], ver: TemplateVersion) -> dict:
    info = project_info(project, node)
    result: dict = {}
    for f in ver.field_schema.get("fields", []) or []:
        if not isinstance(f, dict):
            continue
        src = f.get("autoFill")
        name = f.get("name") or f.get("key")
        if not name:
            continue
        if isinstance(src, str) and src in AUTOFILL_SOURCES:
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
                    request=None) -> tuple[Document, DocumentData]:
    check_project_writable(project, user)
    ver = db.get(TemplateVersion, data.template_version_id)
    if not ver or ver.status != "active":
        err(404, "TEMPLATE_VERSION_UNAVAILABLE", "模板版本不存在或未发布")
    _ensure_category(db, project.id, data.category_id)
    node = None
    if data.structure_node_id:
        node = db.get(StructureNode, data.structure_node_id)
        if not node or node.project_id != project.id:
            err(400, "INVALID_STRUCTURE_NODE", "结构节点不属于该项目")
    computed = compute_autofill(project, node, ver)
    doc = Document(
        project_id=project.id, category_id=data.category_id,
        template_id=ver.template_id, template_version_id=ver.id,
        structure_node_id=data.structure_node_id, title=data.title,
        code=data.code or "", status="draft", version=1,
        created_by=user.id, updated_by=user.id,
    )
    db.add(doc)
    db.flush()
    dd = DocumentData(
        document_id=doc.id, data=_initial_data(ver, computed),
        cells={}, computed=computed,
    )
    db.add(dd)
    db.add(DocumentVersion(
        document_id=doc.id, version=1, data=dd.data, cells={}, computed=computed,
        template_version_id=ver.id, reason="创建资料", change_summary="初始版本",
        created_by=user.id,
    ))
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
        "template": {
            "id": tpl.id, "template_code": tpl.template_code, "template_name": tpl.template_name,
            "version": ver.version, "field_schema": ver.field_schema,
            "table_layout": ver.table_layout, "validation_rules": ver.validation_rules,
            "print_config": ver.print_config,
        },
        "project_info": project_info(project, node),
    }


def save_document(db: Session, user, doc: Document, payload: DocumentSaveIn,
                  request=None) -> tuple[Document, bool]:
    project = db.get(Project, doc.project_id)
    check_project_writable(project, user)
    # PostgreSQL 行锁：并发保存串行化，避免两个请求同时通过版本检查造成丢失更新。
    locked = db.execute(
        select(Document).where(Document.id == doc.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if locked is not None:
        doc = locked
    if payload.version != doc.version:
        # 冲突不静默覆盖：返回服务端最新版本与数据供前端处理
        dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
        err(409, "VERSION_CONFLICT", "资料已被其他用户修改，请重新加载后再保存",
            {"server_version": doc.version, "server_data": dd.data if dd else {},
             "server_cells": dd.cells if dd else {}})
    ver = db.get(TemplateVersion, doc.template_version_id)
    node = db.get(StructureNode, doc.structure_node_id) if doc.structure_node_id else None
    computed = compute_autofill(project, node, ver)
    # 资料级结构覆盖必须先通过布局校验，防止越界/重叠/非法类型进入历史版本
    _layout, layout_errors = resolve_and_validate(ver.table_layout, payload.data)
    if layout_errors:
        err(422, "INVALID_LAYOUT", "表格布局校验失败", layout_errors)
    merged = dict(payload.data)
    for name, value in computed.items():
        merged[name] = value  # 自动填充字段以服务端项目信息为准
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    if not dd:
        dd = DocumentData(document_id=doc.id)
        db.add(dd)
    dd.data, dd.cells, dd.computed = merged, payload.cells, computed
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
        computed=computed, template_version_id=doc.template_version_id,
        reason=payload.reason, change_summary=payload.change_summary or "编辑保存",
        created_by=user.id,
    ))
    record_audit(db, request, "document.save", "document", doc.id, doc.project_id,
                 {"version": doc.version, "reason": payload.reason})
    db.commit()
    db.refresh(doc)
    return doc, True


def validate_document(db: Session, doc: Document) -> ValidateOut:
    dd = db.execute(select(DocumentData).where(DocumentData.document_id == doc.id)).scalar_one_or_none()
    ver = db.get(TemplateVersion, doc.template_version_id)
    data = dd.data if dd else {}
    issues: list[ValidationIssue] = []
    for f in ver.field_schema.get("fields", []) or []:
        if not isinstance(f, dict):
            continue
        name = f.get("name") or f.get("key")
        if not name:
            continue
        value = data.get(name)
        empty = value is None or value == "" or value == []
        if f.get("required") and empty:
            issues.append(ValidationIssue(field=name, message=f"必填字段「{f.get('label', name)}」未填写"))
            continue
        if empty:
            continue
        ftype = f.get("type")
        if ftype == "number":
            try:
                num = float(value)
                if f.get("min") is not None and num < f["min"]:
                    issues.append(ValidationIssue(field=name, message=f"数值小于最小值 {f['min']}"))
                if f.get("max") is not None and num > f["max"]:
                    issues.append(ValidationIssue(field=name, message=f"数值大于最大值 {f['max']}"))
            except (ValueError, TypeError):
                issues.append(ValidationIssue(field=name, message="必须为数字"))
        if ftype == "date":
            try:
                datetime.strptime(str(value), "%Y-%m-%d")
            except ValueError:
                issues.append(ValidationIssue(field=name, message="日期格式应为 YYYY-MM-DD"))
        if ftype in {"select", "multiselect"}:
            opts = [str(o.get("value", o)) if isinstance(o, dict) else str(o) for o in f.get("options", [])]
            vals = value if isinstance(value, list) else [value]
            for v in vals:
                if str(v) not in opts:
                    issues.append(ValidationIssue(field=name, message=f"选项 {v} 不在允许范围内"))
        if f.get("pattern"):
            try:
                if not re.match(str(f["pattern"]), str(value)):
                    issues.append(ValidationIssue(field=name, message="格式校验失败"))
            except re.error:
                pass
    # 表格级/行级/单元格级校验（v1.1 新增，旧模板无此配置时自动跳过）
    table_rules = ver.validation_rules.get("table_rules") or {}
    cells = (dd.cells if dd else {}) or {}
    layout = resolve_layout(ver.table_layout, data)

    def cell_text(ref: str) -> str:
        raw = cells.get(ref, "")
        if isinstance(raw, dict):
            raw = raw.get("value", raw.get("text", ""))
        return "" if raw is None else str(raw).strip()

    for ref in table_rules.get("required_cells", []) or []:
        ref = str(ref).upper()
        if not cell_text(ref):
            issues.append(ValidationIssue(field=ref, message=f"单元格 {ref} 为必填"))

    for i, rule in enumerate(table_rules.get("cell_rules", []) or []):
        if not isinstance(rule, dict):
            continue
        ref = str(rule.get("ref", "")).upper()
        value = cell_text(ref)
        if not ref or not value:
            continue
        ctype = rule.get("type")
        message = rule.get("message") or f"单元格 {ref} 格式校验失败"
        if ctype == "number":
            try:
                num = float(value)
                if rule.get("min") is not None and num < float(rule["min"]):
                    issues.append(ValidationIssue(field=ref, message=message))
                if rule.get("max") is not None and num > float(rule["max"]):
                    issues.append(ValidationIssue(field=ref, message=message))
            except (TypeError, ValueError):
                issues.append(ValidationIssue(field=ref, message=message))
        elif ctype == "date":
            try:
                datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                issues.append(ValidationIssue(field=ref, message=message))
        if rule.get("pattern"):
            try:
                if not re.match(str(rule["pattern"]), value):
                    issues.append(ValidationIssue(field=ref, message=message))
            except re.error:
                pass

    for rule in table_rules.get("row_rules", []) or []:
        if not isinstance(rule, dict):
            continue
        try:
            row = int(rule.get("row"))
        except (TypeError, ValueError):
            continue
        if not 0 <= row < layout["rows"]:
            continue
        required_cols = rule.get("required_cols") or []
        for col in required_cols:
            try:
                col_idx = int(col)
            except (TypeError, ValueError):
                pos = ref_to_rc(str(col))
                col_idx = pos[1] if pos else -1
            ref = rc_to_ref(row, col_idx)
            if not cell_text(ref):
                issues.append(ValidationIssue(
                    field=ref, message=rule.get("message") or f"第 {row + 1} 行必填单元格 {ref} 未填写"))

    for rule in ver.validation_rules.get("rules", []) or []:
        if not isinstance(rule, dict):
            continue
        expr = str(rule.get("expression", ""))
        # 仅支持受控的简单比较表达式 a >= b，不执行任意代码
        m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\s*(>=|<=|>|<|==)\s*([A-Za-z_][A-Za-z0-9_]*)", expr.strip())
        if m:
            left, op, right = m.groups()
            try:
                a, b = float(data.get(left, 0)), float(data.get(right, 0))
                ok = {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b, "==": a == b}[op]
                if not ok:
                    issues.append(ValidationIssue(field=left, message=rule.get("message", "业务规则校验失败")))
            except (ValueError, TypeError):
                pass
    return ValidateOut(valid=len(issues) == 0, issues=issues)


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
    doc.version = new_v
    doc.updated_by = user.id
    db.add(dd)
    db.add(doc)
    db.add(DocumentVersion(
        document_id=doc.id, version=new_v, data=dd.data, cells=dd.cells,
        computed=dd.computed, template_version_id=ver.template_version_id,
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
    _ensure_category(db, target_project_id, data.target_category_id)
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
    db.add(DocumentData(document_id=new_doc.id, data=new_data,
                        cells=dict(src_dd.cells) if src_dd else {}, computed=computed))
    db.add(DocumentVersion(document_id=new_doc.id, version=1, data=new_data,
                           cells=dict(src_dd.cells) if src_dd else {}, computed=computed,
                           template_version_id=doc.template_version_id,
                           reason="复制资料", change_summary="由副本创建", created_by=user.id))
    db.add(DocumentRelation(from_document_id=doc.id, to_document_id=new_doc.id, relation_type="copy"))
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
