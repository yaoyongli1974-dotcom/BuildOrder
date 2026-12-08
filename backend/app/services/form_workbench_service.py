"""v2.1 资料员模式：五张表的最小填表/派生闭环。

边界（doc 47/48）：
1. 这是表间派生引擎的验证样机，不是陕西官方表格；表号/表头/签字栏待官方表格替换；
2. 工程数据字典暂时复用 `Project.basic_info`，不新增表；
3. 填好的表复用现有 `documents` + `document_versions`，不复制一套存储；
4. 第一版只做 copy/map 派生，不做合格判定、监理签字、抽样数量或检测结论。
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import err
from app.models.document import Document, DocumentData
from app.models.form_workbench import FormFieldOrigin
from app.models.project import Project
from app.models.structure import StructureNode
from app.models.template import Template, TemplateVersion
from app.models.user import User
from app.schemas.document import DocumentCreate, DocumentSaveIn
from app.schemas.template import TemplateCreate
from app.services import document_service, template_service
from app.services.permission import check_project_access, check_project_writable

PUBLISHED = ("published", "active")


def _f(key: str, label: str, *, section: str, required: bool = False,
       kind: str = "text") -> dict:
    return {"key": key, "label": label, "section": section, "required": required,
            "type": kind}


HEADER = [
    _f("header.project", "工程名称", section="表头", required=True),
    _f("header.unit", "施工单位", section="表头"),
    _f("header.supervision", "监理单位", section="表头"),
    _f("header.part", "验收部位", section="表头", required=True),
    _f("header.axis", "轴线/标高", section="表头"),
    _f("header.date", "日期", section="表头", required=True),
    _f("header.doc_no", "资料编号", section="表头"),
]
SIGN = [
    _f("signature.operator", "施工员", section="签字"),
    _f("signature.supervisor", "监理工程师", section="签字"),
]

FORM_SPECS: list[dict] = [
    {
        "code": "F-CON-01", "template_code": "FORM-CON-01",
        "name": "模板安装检验批质量验收记录", "document_type": "检验批",
        "derive_from": [],
        "fields": HEADER + [
            _f("template.type", "模板类型", section="模板安装"),
            _f("template.support", "支架体系", section="模板安装"),
            _f("template.dimensions", "截面尺寸", section="模板安装"),
            _f("template.flatness", "表面平整度", section="模板安装"),
            _f("template.verticality", "垂直度", section="模板安装"),
            _f("template.joints", "接缝处理", section="模板安装"),
            _f("inspection.result", "检查结果", section="验收结论"),
        ] + SIGN,
    },
    {
        "code": "F-CON-02", "template_code": "FORM-CON-02",
        "name": "钢筋安装检验批质量验收记录", "document_type": "检验批",
        "derive_from": [],
        "fields": HEADER + [
            _f("rebar.grade", "钢筋牌号", section="钢筋安装"),
            _f("rebar.spec", "钢筋规格", section="钢筋安装"),
            _f("rebar.quantity", "钢筋数量", section="钢筋安装"),
            _f("rebar.spacing", "间距", section="钢筋安装"),
            _f("rebar.cover", "保护层厚度", section="钢筋安装"),
            _f("rebar.connection", "连接方式", section="钢筋安装"),
            _f("rebar.joint_percent", "接头百分率", section="钢筋安装"),
            _f("rebar.anchorage", "锚固长度", section="钢筋安装"),
            _f("inspection.result", "检查结果", section="验收结论"),
        ] + SIGN,
    },
    {
        "code": "F-CON-03", "template_code": "FORM-CON-03",
        "name": "钢筋隐蔽工程验收记录", "document_type": "隐蔽验收",
        "derive_from": ["F-CON-02"],
        "fields": HEADER + [
            _f("hidden.rebar_grade", "钢筋牌号", section="隐蔽内容"),
            _f("hidden.rebar_spec", "钢筋规格", section="隐蔽内容"),
            _f("hidden.quantity", "钢筋数量", section="隐蔽内容"),
            _f("hidden.spacing", "间距", section="隐蔽内容"),
            _f("hidden.cover", "保护层厚度", section="隐蔽内容"),
            _f("hidden.connection", "连接方式", section="隐蔽内容"),
            _f("hidden.joint_percent", "接头百分率", section="隐蔽内容"),
            _f("hidden.inspection_no", "对应检验批编号", section="隐蔽内容"),
            _f("hidden.date", "隐蔽日期", section="隐蔽内容"),
            _f("hidden.attachment", "影像/附件说明", section="隐蔽内容"),
        ] + SIGN,
    },
    {
        "code": "F-CON-04", "template_code": "FORM-CON-04",
        "name": "混凝土浇筑记录", "document_type": "施工记录",
        "derive_from": ["F-CON-01", "F-CON-02"],
        "fields": HEADER + [
            _f("pour.date", "浇筑日期", section="浇筑"),
            _f("pour.start", "开始时间", section="浇筑"),
            _f("pour.end", "结束时间", section="浇筑"),
            _f("pour.grade", "混凝土强度等级", section="浇筑"),
            _f("pour.volume", "浇筑方量", section="浇筑"),
            _f("pour.slump", "坍落度", section="浇筑"),
            _f("pour.method", "浇筑方式", section="浇筑"),
            _f("pour.weather", "天气", section="浇筑"),
            _f("pour.specimen_no", "试块编号", section="浇筑"),
            _f("pour.formwork_check", "模板检验批编号", section="前置检查"),
            _f("pour.rebar_check", "钢筋检验批编号", section="前置检查"),
        ] + SIGN,
    },
    {
        "code": "F-CON-05", "template_code": "FORM-CON-05",
        "name": "混凝土施工检验批质量验收记录", "document_type": "检验批",
        "derive_from": ["F-CON-04"],
        "fields": HEADER + [
            _f("lot.grade", "混凝土强度等级", section="检验批"),
            _f("lot.date", "施工日期", section="检验批"),
            _f("lot.volume", "浇筑方量", section="检验批"),
            _f("lot.slump", "坍落度", section="检验批"),
            _f("lot.specimen_no", "试块编号", section="检验批"),
            _f("lot.curing", "养护方式", section="检验批"),
            _f("lot.result", "检查结果", section="验收结论"),
        ] + SIGN,
    },
]

SPEC_BY_CODE = {spec["code"]: spec for spec in FORM_SPECS}


def _spec(form_code: str) -> dict:
    spec = SPEC_BY_CODE.get(form_code)
    if not spec:
        err(404, "FORM_NOT_FOUND", "表格不存在")
    return spec


def _node(db: Session, project_id: str, node_id: Optional[str]) -> Optional[StructureNode]:
    if not node_id:
        return None
    node = db.get(StructureNode, node_id)
    if not node or node.project_id != project_id:
        err(400, "INVALID_STRUCTURE_NODE", "结构节点不属于该项目")
    return node


def _node_label(db: Session, node: Optional[StructureNode]) -> str:
    if node is None:
        return ""
    parts = [node.name]
    parent_id = node.parent_id
    seen = set()
    while parent_id and parent_id not in seen:
        seen.add(parent_id)
        parent = db.get(StructureNode, parent_id)
        if not parent:
            break
        parts.append(parent.name)
        parent_id = parent.parent_id
    return " / ".join(reversed(parts))


def _dictionary(db: Session, project: Project, node: Optional[StructureNode]) -> dict:
    info = project.basic_info or {}
    return {
        "header.project": project.name,
        "header.unit": project.construction_unit,
        "header.supervision": project.supervision_unit,
        "header.part": _node_label(db, node),
        "header.axis": str(info.get("axis") or ""),
        "header.date": date.today().isoformat(),
    }


def _clean(spec: dict, data: dict) -> dict:
    allowed = {f["key"] for f in spec["fields"]}
    return {k: ("" if v is None else str(v)) for k, v in (data or {}).items() if k in allowed}


def _template_version(db: Session, user: User, spec: dict) -> TemplateVersion:
    tpl = db.execute(select(Template).where(
        Template.template_code == spec["template_code"])).scalar_one_or_none()
    if tpl is not None:
        ver = db.execute(select(TemplateVersion).where(
            TemplateVersion.template_id == tpl.id,
            TemplateVersion.version == tpl.current_version,
        )).scalar_one_or_none()
        if ver is None or ver.status not in PUBLISHED:
            err(409, "FORM_TEMPLATE_NOT_READY", "表格模板尚未发布")
        return ver
    fields = [{"name": f["key"], "label": f["label"], "type": "text",
               "required": f["required"], "section": f["section"]}
              for f in spec["fields"]]
    tpl, ver = template_service.create_template(db, TemplateCreate(
        template_code=spec["template_code"], template_name=spec["name"],
        category="混凝土结构", document_type=spec["document_type"],
        standard_code="GB 50204-2015", standard_name="混凝土结构工程施工质量验收规范",
        standard_version="2015", visibility="public",
        description="资料员模式原型表；表号/表头/签字栏待陕西官方表格替换。",
        field_schema={"fields": fields},
        table_layout={"rows": max(10, len(fields)), "cols": 1},
        publish=True,
    ), user.id)
    return ver


def _latest_doc(db: Session, project_id: str, template_code: str,
                node_id: Optional[str]) -> Optional[Document]:
    stmt = (select(Document).join(Template, Template.id == Document.template_id)
            .where(Document.project_id == project_id,
                   Template.template_code == template_code))
    if node_id:
        stmt = stmt.where(Document.structure_node_id == node_id)
    return db.execute(stmt.order_by(Document.updated_at.desc())).scalars().first()


def _origin_rows(db: Session, doc: Document) -> dict[str, FormFieldOrigin]:
    rows = db.execute(select(FormFieldOrigin).where(
        FormFieldOrigin.document_id == doc.id)).scalars().all()
    return {row.field_key: row for row in rows}


def _origin_out(rows: dict[str, FormFieldOrigin]) -> dict:
    return {
        key: {
            "source_form_code": row.source_form_code,
            "source_name": SPEC_BY_CODE.get(row.source_form_code, {}).get("name", ""),
            "overridden": row.overridden,
        }
        for key, row in rows.items()
    }


def _instance(db: Session, doc: Optional[Document]) -> Optional[dict]:
    if doc is None:
        return None
    dd = db.execute(select(DocumentData).where(
        DocumentData.document_id == doc.id)).scalar_one_or_none()
    return {
        "id": doc.id, "title": doc.title, "status": doc.status,
        "version": doc.version, "updated_at": doc.updated_at,
        "values": (dd.data if dd else {}) or {},
        "origins": _origin_out(_origin_rows(db, doc)),
    }


def _save_values(db: Session, user: User, request: Optional[Request], project_id: str,
                 node: Optional[StructureNode], spec: dict, values: dict,
                 status: str = "editing", origins: Optional[dict] = None) -> dict:
    ver = _template_version(db, user, spec)
    project = db.get(Project, project_id)
    if not project:
        err(404, "PROJECT_NOT_FOUND", "项目不存在")
    doc = _latest_doc(db, project_id, spec["template_code"], node.id if node else None)
    merged = dict(values)
    old_origins: dict[str, FormFieldOrigin] = {}
    if doc is not None:
        old_origins = _origin_rows(db, doc)
        dd = db.execute(select(DocumentData).where(
            DocumentData.document_id == doc.id)).scalar_one_or_none()
        merged = {**((dd.data if dd else {}) or {}), **merged}
        document_service.save_document(
            db, user, doc,
            DocumentSaveIn(version=doc.version, data=merged, status=status),
            request,
        )
        db.refresh(doc)
    else:
        title = spec["name"] + (f" · {node.name}" if node else "")
        doc, _ = document_service.create_document(
            db, user, project,
            DocumentCreate(template_version_id=ver.id, title=title,
                           code=str(merged.get("header.doc_no") or ""),
                           structure_node_id=node.id if node else None),
            request, seed_data=merged,
        )

    # 手工保存：派生字段一旦被改，就标记为人工覆盖，后续生成不再静默冲掉。
    if origins is None:
        for key, row in old_origins.items():
            if key in merged and (str(merged[key]) != (row.source_value or "")):
                row.source_value = str(merged[key])
                row.overridden = True
                db.add(row)
    else:
        for key, meta in origins.items():
            row = old_origins.get(key) or FormFieldOrigin(
                document_id=doc.id, field_key=key)
            row.source_form_code = meta["source_form_code"]
            row.source_document_id = meta.get("source_document_id")
            row.source_field = meta["source_field"]
            row.source_value = str(merged.get(key, ""))
            row.overridden = bool(old_origins.get(key) and old_origins[key].overridden)
            db.add(row)
    db.commit()
    return _instance(db, doc) or {}


def workbench(db: Session, user: User, project_id: str,
              node_id: Optional[str] = None) -> dict:
    project = check_project_access(db, user, project_id)
    node = _node(db, project_id, node_id)
    nodes = list(db.execute(select(StructureNode).where(
        StructureNode.project_id == project_id).order_by(
        StructureNode.sort_order, StructureNode.name)).scalars().all())
    forms = []
    for spec in FORM_SPECS:
        doc = _latest_doc(db, project_id, spec["template_code"], node.id if node else None)
        sources = []
        missing = []
        if not doc and spec["derive_from"]:
            for code in spec["derive_from"]:
                src_spec = SPEC_BY_CODE[code]
                src = _latest_doc(db, project_id, src_spec["template_code"],
                                  node.id if node else None)
                if src:
                    sources.append({"code": code, "name": src_spec["name"], "id": src.id})
                else:
                    missing.append({"code": code, "name": src_spec["name"]})
        forms.append({
            "code": spec["code"], "name": spec["name"],
            "document_type": spec["document_type"],
            "fields": spec["fields"], "derive_from": spec["derive_from"],
            "instance": _instance(db, doc),
            "can_generate": bool(not doc and spec["derive_from"] and not missing),
            "sources": sources, "missing_sources": missing,
        })
    return {
        "project": {"id": project.id, "name": project.name, "code": project.code},
        "node": ({"id": node.id, "name": node.name,
                  "label": _node_label(db, node)} if node else None),
        "nodes": [{"id": n.id, "name": n.name, "node_type": n.node_type,
                   "parent_id": n.parent_id, "label": _node_label(db, n)} for n in nodes],
        "dictionary": _dictionary(db, project, node),
        "forms": forms,
    }


def save_form(db: Session, user: User, request: Request, project_id: str,
              form_code: str, data: dict, node_id: Optional[str] = None,
              status: str = "editing") -> dict:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    spec = _spec(form_code)
    node = _node(db, project_id, node_id)
    cleaned = _clean(spec, data)
    # 字典里已有值的表头字段只读；空字段允许表内补录并回写工程。
    values = dict(cleaned)
    values.update({k: v for k, v in _dictionary(db, project, node).items() if v})
    info = dict(project.basic_info or {})
    changed = False
    for key, field in (("header.axis", "axis"), ("header.unit", "construction_unit"),
                       ("header.supervision", "supervision_unit")):
        value = cleaned.get(key, "").strip()
        if value and not getattr(project, field, ""):
            setattr(project, field, value)
            changed = True
        elif key == "header.axis" and value and not info.get("axis"):
            info["axis"] = value
            changed = True
    if changed:
        project.basic_info = info
        db.add(project)
    return {"instance": _save_values(db, user, request, project_id, node, spec,
                                     values, status)}


def _mapped(source_values: dict, mapping: dict[str, str]) -> dict:
    return {dst: source_values.get(src, "") for dst, src in mapping.items()}


DERIVE_MAP: dict[str, dict] = {
    "F-CON-03": {
        "hidden.rebar_grade": "rebar.grade",
        "hidden.rebar_spec": "rebar.spec",
        "hidden.quantity": "rebar.quantity",
        "hidden.spacing": "rebar.spacing",
        "hidden.cover": "rebar.cover",
        "hidden.connection": "rebar.connection",
        "hidden.joint_percent": "rebar.joint_percent",
        "hidden.inspection_no": "header.doc_no",
    },
    "F-CON-05": {
        "lot.grade": "pour.grade",
        "lot.date": "pour.date",
        "lot.volume": "pour.volume",
        "lot.slump": "pour.slump",
        "lot.specimen_no": "pour.specimen_no",
    },
}


def generate_form(db: Session, user: User, request: Request, project_id: str,
                  form_code: str, node_id: Optional[str] = None) -> dict:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    spec = _spec(form_code)
    if not spec["derive_from"]:
        err(409, "FORM_NOT_DERIVABLE", "该表没有可自动生成的上游表")
    node = _node(db, project_id, node_id)
    values = _dictionary(db, project, node)
    target = _latest_doc(db, project_id, spec["template_code"], node.id if node else None)
    old_origins = _origin_rows(db, target) if target else {}
    origins: dict = {}

    def take(source_code: str, source_doc: Document, source_values: dict,
             mapping: dict[str, str]):
        for dst, src in mapping.items():
            prev = old_origins.get(dst)
            if prev and prev.overridden:
                continue
            values[dst] = source_values.get(src, "")
            origins[dst] = {
                "source_form_code": source_code, "source_document_id": source_doc.id,
                "source_field": src,
            }

    missing = []
    for code in spec["derive_from"]:
        src_spec = SPEC_BY_CODE[code]
        doc = _latest_doc(db, project_id, src_spec["template_code"],
                          node.id if node else None)
        if not doc:
            missing.append(src_spec["name"])
            continue
        dd = db.execute(select(DocumentData).where(
            DocumentData.document_id == doc.id)).scalar_one_or_none()
        source_values = (dd.data if dd else {}) or {}
        if code == "F-CON-01" and form_code == "F-CON-04":
            take(code, doc, source_values, {"pour.formwork_check": "header.doc_no"})
        elif code == "F-CON-02" and form_code == "F-CON-04":
            take(code, doc, source_values, {"pour.rebar_check": "header.doc_no"})
        elif code == "F-CON-02" and form_code == "F-CON-03":
            take(code, doc, source_values, DERIVE_MAP["F-CON-03"])
        elif code == "F-CON-04" and form_code == "F-CON-05":
            take(code, doc, source_values, DERIVE_MAP["F-CON-05"])
    if missing:
        err(409, "FORM_SOURCE_MISSING", "缺少上游表，不能自动生成",
            {"missing": missing})
    if form_code == "F-CON-03":
        values.setdefault("hidden.date", date.today().isoformat())
    if form_code == "F-CON-05":
        values.setdefault("lot.date", date.today().isoformat())
    saved = _save_values(db, user, request, project_id, node, spec, values,
                         "editing", origins)
    source_fields = DERIVE_MAP.get(form_code, {})
    manual = [f["key"] for f in spec["fields"]
              if f["key"] not in source_fields
              and not f["key"].startswith("signature.")
              and f["key"] not in ("header.project", "header.unit", "header.supervision",
                                   "header.part", "header.axis", "header.date",
                                   "hidden.date", "lot.date")]
    return {"instance": saved, "manual_fields": manual}
