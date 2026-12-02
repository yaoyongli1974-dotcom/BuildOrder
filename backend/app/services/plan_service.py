"""v2.0 P2：资料计划服务。

生成依据（按优先级）：
1. 项目资料目录中 `required_qty` 非空且大于 0 的节点（catalog 来源）；
2. 生效的工序-资料规则（process 来源），同一 (category_code, location) 覆盖目录来源，
   以便用工序规则补全模板与数量。

幂等：以「项目 + 计划编码」维一活动计划，重复提交只补新增计划项，不重复生成。
"""
from datetime import date
from typing import Optional

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.document import DocumentCategory
from app.models.organization import OrganizationMember
from app.models.plan import (
    PLAN_ITEM_STATUSES, DocumentPlan, DocumentPlanItem, PlanChangeLog,
)
from app.models.process import ConstructionProcess, ProcessDocumentRule
from app.models.project import Project, ProjectMember
from app.models.standard import StandardSet
from app.models.structure import StructureNode
from app.models.user import User
from app.services.permission import check_project_access, check_project_writable

# 可作为「施工部位」展开的节点类型
LOCATION_TYPES = ("unit", "building", "floor", "zone", "part")
DONE_STATUSES = ("approved", "waived", "not_applicable")


def _resolve_set(db: Session, project: Project, standard_set_id: Optional[str]) -> Optional[StandardSet]:
    set_id = standard_set_id or project.standard_set_id
    if not set_id:
        return None
    row = db.get(StandardSet, set_id)
    if not row:
        err(404, "STANDARD_SET_NOT_FOUND", "标准包不存在")
    if row.status != "published":
        err(409, "STANDARD_SET_NOT_PUBLISHED", "只能基于已发布的标准包生成资料计划")
    return row


def _location_nodes(db: Session, project_id: str, node_ids: list[str]) -> list[StructureNode]:
    if node_ids:
        rows = list(db.execute(
            select(StructureNode).where(StructureNode.id.in_(node_ids))
        ).scalars().all())
        bad = [r for r in rows if r.project_id != project_id]
        if bad or len(rows) != len(set(node_ids)):
            err(400, "INVALID_STRUCTURE_NODE", "生成范围包含不属于该项目的部位")
        return rows
    return list(db.execute(
        select(StructureNode).where(
            StructureNode.project_id == project_id,
            StructureNode.node_type.in_(LOCATION_TYPES),
        ).order_by(StructureNode.sort_order, StructureNode.created_at)
    ).scalars().all())


def _categories(db: Session, project_id: str, category_codes: list[str]) -> list[DocumentCategory]:
    stmt = select(DocumentCategory).where(
        DocumentCategory.project_id == project_id,
        DocumentCategory.required_qty.is_not(None),
        DocumentCategory.required_qty > 0,
    )
    if category_codes:
        stmt = stmt.where(DocumentCategory.code.in_(category_codes))
    return list(db.execute(
        stmt.order_by(DocumentCategory.sort_order, DocumentCategory.created_at)
    ).scalars().all())


def _collect(db: Session, project: Project, payload, nodes: list[StructureNode]) -> list[dict]:
    """组装候选计划项，按 (category_code, location_key) 去重，工序规则覆盖目录来源。"""
    categories = _categories(db, project.id, payload.scope.category_codes)
    by_code = {c.code: c for c in categories if c.code}
    node_ids = {n.id for n in nodes}
    bucket: dict[tuple[str, str], dict] = {}
    order = 0

    for cat in categories:
        if not cat.code:
            continue
        for node in nodes:
            key = (cat.code, node.id)
            bucket[key] = {
                "category_id": cat.id,
                "category_code": cat.code,
                "category_name": cat.name,
                "structure_node_id": node.id,
                "location_key": node.id,
                "location_name": node.name,
                "process_id": None,
                "rule_id": None,
                "template_code": cat.default_template_code or "",
                "required_qty": int(cat.required_qty or 1),
                "source": "catalog",
                "sort_order": order,
                "attributes": {"standard_clause_refs": list(cat.standard_clause_refs or [])},
            }
            order += 1

    if payload.scope.include_process_rules:
        rules = list(db.execute(
            select(ProcessDocumentRule).where(
                ProcessDocumentRule.project_id == project.id,
                ProcessDocumentRule.active.is_(True),
            ).order_by(ProcessDocumentRule.priority.desc())
        ).scalars().all())
        for rule in rules:
            process = db.get(ConstructionProcess, rule.process_id) if rule.process_id else None
            if process and process.status == "cancelled":
                continue
            location_id = process.structure_node_id if process else None
            if location_id and payload.scope.node_ids and location_id not in node_ids:
                continue
            if location_id and not payload.scope.node_ids and location_id not in node_ids:
                continue
            cat = by_code.get(rule.category_code)
            if payload.scope.category_codes and rule.category_code not in payload.scope.category_codes:
                continue
            node = next((n for n in nodes if n.id == location_id), None)
            key = (rule.category_code, location_id or "")
            bucket[key] = {
                "category_id": cat.id if cat else None,
                "category_code": rule.category_code,
                "category_name": cat.name if cat else (rule.description or rule.category_code),
                "structure_node_id": location_id or None,
                "location_key": location_id or "",
                "location_name": node.name if node else "",
                "process_id": process.id if process else None,
                "rule_id": rule.id,
                "template_code": rule.template_code or (cat.default_template_code if cat else ""),
                "required_qty": max(int(rule.required_qty or 0), 0),
                "source": "process",
                "sort_order": order,
                "attributes": {
                    "standard_clause_refs": list(rule.standard_clause_refs or []),
                    "trigger": rule.trigger,
                    "offset_days": rule.offset_days,
                },
            }
            order += 1

    items = [v for v in bucket.values() if v["required_qty"] > 0]
    items.sort(key=lambda x: (x["category_code"], x["sort_order"]))
    for i, item in enumerate(items):
        item["sort_order"] = i
    return items


def _summary(items: list[dict]) -> dict:
    by_source: dict[str, int] = {}
    for item in items:
        by_source[item["source"]] = by_source.get(item["source"], 0) + 1
    return {"total": len(items), "by_source": by_source}


def generate(db: Session, user: User, request: Request, project_id: str, payload) -> dict:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    standard_set = _resolve_set(db, project, payload.standard_set_id)
    nodes = _location_nodes(db, project_id, payload.scope.node_ids)
    candidates = _collect(db, project, payload, nodes)
    if not candidates:
        err(422, "PLAN_EMPTY", "没有可生成的资料计划项；请先配置目录必做数量或工序规则")

    if payload.mode == "preview":
        return {
            "mode": "preview",
            "standard_set_id": standard_set.id if standard_set else None,
            "catalog_id": payload.catalog_id,
            "total": len(candidates),
            "created": 0,
            "skipped": 0,
            "plan_id": None,
            "version": None,
            "by_source": _summary(candidates)["by_source"],
            "items": [_preview_item(c) for c in candidates],
        }

    plan = db.execute(
        select(DocumentPlan).where(
            DocumentPlan.project_id == project_id,
            DocumentPlan.code == payload.code,
            DocumentPlan.status == "active",
        )
    ).scalars().first()

    existing: set[tuple[str, str]] = set()
    if plan:
        existing = {
            (row.category_code, row.location_key)
            for row in db.execute(
                select(DocumentPlanItem).where(DocumentPlanItem.plan_id == plan.id)
            ).scalars().all()
        }
    else:
        max_version = db.execute(
            select(func.max(DocumentPlan.version)).where(
                DocumentPlan.project_id == project_id, DocumentPlan.code == payload.code)
        ).scalar()
        plan = DocumentPlan(
            project_id=project_id,
            standard_set_id=standard_set.id if standard_set else None,
            catalog_id=payload.catalog_id,
            code=payload.code,
            version=int(max_version or 0) + 1,
            status="active",
            generated_by=user.id,
            generated_at=utcnow(),
            created_by=user.id,
        )
        db.add(plan)
        db.flush()

    to_create = [c for c in candidates if (c["category_code"], c["location_key"]) not in existing]
    for item in to_create:
        db.add(DocumentPlanItem(
            plan_id=plan.id,
            project_id=project_id,
            category_id=item["category_id"],
            category_code=item["category_code"],
            category_name=item["category_name"],
            structure_node_id=item["structure_node_id"],
            location_key=item["location_key"],
            location_name=item["location_name"],
            process_id=item["process_id"],
            rule_id=item["rule_id"],
            template_code=item["template_code"],
            required_qty=item["required_qty"],
            status="pending",
            source=item["source"],
            due_date=payload.due_date,
            sort_order=item["sort_order"],
            attributes=item["attributes"],
        ))

    summary = _summary(candidates)
    summary.update({
        "created": len(to_create),
        "skipped": len(candidates) - len(to_create),
    })
    plan.summary = summary
    db.add(plan)
    db.add(PlanChangeLog(
        plan_id=plan.id,
        action="create",
        reason="",
        after={"created": len(to_create), "skipped": len(candidates) - len(to_create),
               "total": len(candidates)},
        actor_id=user.id,
    ))
    record_audit(db, request, "plan.generate", "document_plan", plan.id, project_id,
                 {"code": plan.code, "version": plan.version,
                  "created": len(to_create), "skipped": len(candidates) - len(to_create)})
    db.commit()
    db.refresh(plan)
    return {
        "mode": "commit",
        "standard_set_id": plan.standard_set_id,
        "catalog_id": plan.catalog_id,
        "total": len(candidates),
        "created": len(to_create),
        "skipped": len(candidates) - len(to_create),
        "plan_id": plan.id,
        "version": plan.version,
        "by_source": summary["by_source"],
        "items": [],
    }


def _preview_item(item: dict) -> dict:
    return {
        "category_code": item["category_code"],
        "category_name": item["category_name"],
        "structure_node_id": item["structure_node_id"],
        "location_name": item["location_name"],
        "template_code": item["template_code"],
        "required_qty": item["required_qty"],
        "source": item["source"],
        "process_id": item["process_id"],
        "rule_id": item["rule_id"],
        "sort_order": item["sort_order"],
    }


# ------------------------------------------------------------------ 查询

def list_plans(db: Session, user: User, project_id: str) -> list[DocumentPlan]:
    check_project_access(db, user, project_id, "viewer")
    return list(db.execute(
        select(DocumentPlan).where(DocumentPlan.project_id == project_id)
        .order_by(DocumentPlan.created_at.desc())
    ).scalars().all())


def _plan(db: Session, plan_id: str) -> DocumentPlan:
    row = db.get(DocumentPlan, plan_id)
    if not row:
        err(404, "PLAN_NOT_FOUND", "资料计划不存在")
    return row


def get_plan(db: Session, user: User, plan_id: str) -> DocumentPlan:
    row = _plan(db, plan_id)
    check_project_access(db, user, row.project_id, "viewer")
    return row


def list_items(db: Session, user: User, plan_id: str, *, status: str = "",
               professional: str = "", node_id: str = "", owner_id: str = "",
               due_before: Optional[date] = None, keyword: str = "") -> list[DocumentPlanItem]:
    plan = _plan(db, plan_id)
    check_project_access(db, user, plan.project_id, "viewer")
    stmt = select(DocumentPlanItem).where(DocumentPlanItem.plan_id == plan_id)
    if status:
        stmt = stmt.where(DocumentPlanItem.status == status)
    if node_id:
        stmt = stmt.where(DocumentPlanItem.structure_node_id == node_id)
    if owner_id:
        stmt = stmt.where(DocumentPlanItem.owner_id == owner_id)
    if due_before:
        stmt = stmt.where(DocumentPlanItem.due_date.is_not(None),
                          DocumentPlanItem.due_date <= due_before)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(DocumentPlanItem.category_name.ilike(like)
                          | DocumentPlanItem.category_code.ilike(like)
                          | DocumentPlanItem.location_name.ilike(like))
    return list(db.execute(
        stmt.order_by(DocumentPlanItem.sort_order, DocumentPlanItem.created_at)
    ).scalars().all())


def _item(db: Session, item_id: str) -> DocumentPlanItem:
    row = db.get(DocumentPlanItem, item_id)
    if not row:
        err(404, "PLAN_ITEM_NOT_FOUND", "资料计划项不存在")
    return row


def update_item(db: Session, user: User, request: Request, item_id: str, payload) -> DocumentPlanItem:
    row = _item(db, item_id)
    min_role = "reviewer" if payload.status in ("approved", "waived") else "editor"
    project = check_project_access(db, user, row.project_id, min_role)
    check_project_writable(project, user)
    data = payload.model_dump(exclude_unset=True)
    reason = data.pop("reason", "")
    if data.get("status") and data["status"] not in PLAN_ITEM_STATUSES:
        err(422, "INVALID_PLAN_ITEM_STATUS", "非法的计划项状态")
    before = {k: getattr(row, k) for k in data if hasattr(row, k)}
    if "owner_id" in data and data["owner_id"]:
        exists = db.get(User, data["owner_id"])
        if not exists:
            err(400, "INVALID_OWNER", "责任人不存在")
    for key, value in data.items():
        setattr(row, key, value)
    if data.get("status") == "waived":
        row.waiver_reason = reason
    db.add(row)
    action = "waive" if data.get("status") == "waived" else "update"
    db.add(PlanChangeLog(
        plan_id=row.plan_id, item_id=row.id, action=action, reason=reason,
        before=_jsonable(before), after=_jsonable(data), actor_id=user.id,
    ))
    record_audit(db, request, f"plan.item.{action}", "document_plan_item", row.id,
                 row.project_id, {"reason": reason, "changed": list(data.keys())})
    db.commit()
    db.refresh(row)
    return row


def _jsonable(data: dict) -> dict:
    out = {}
    for key, value in data.items():
        out[key] = value.isoformat() if hasattr(value, "isoformat") else value
    return out


def summary(db: Session, user: User, plan_id: str) -> dict:
    plan = _plan(db, plan_id)
    check_project_access(db, user, plan.project_id, "viewer")
    rows = list(db.execute(
        select(DocumentPlanItem.status, DocumentPlanItem.source, DocumentPlanItem.owner_id,
               DocumentPlanItem.due_date)
        .where(DocumentPlanItem.plan_id == plan_id)
    ).all())
    by_status: dict[str, int] = {}
    by_source: dict[str, int] = {}
    by_owner: dict[str, int] = {}
    overdue = 0
    today = date.today()
    for status, source, owner_id, due in rows:
        by_status[status] = by_status.get(status, 0) + 1
        by_source[source] = by_source.get(source, 0) + 1
        if owner_id:
            by_owner[owner_id] = by_owner.get(owner_id, 0) + 1
        if due and due < today and status not in DONE_STATUSES:
            overdue += 1
    total = len(rows)
    done = sum(by_status.get(s, 0) for s in DONE_STATUSES)
    return {
        "plan_id": plan_id,
        "total": total,
        "by_status": by_status,
        "by_source": by_source,
        "by_owner": by_owner,
        "completion_rate": round(done / total, 4) if total else 0.0,
        "overdue": overdue,
    }


def change_logs(db: Session, user: User, plan_id: str) -> list[PlanChangeLog]:
    plan = _plan(db, plan_id)
    check_project_access(db, user, plan.project_id, "viewer")
    return list(db.execute(
        select(PlanChangeLog).where(PlanChangeLog.plan_id == plan_id)
        .order_by(PlanChangeLog.created_at.desc())
    ).scalars().all())


def _accessible_project_ids(db: Session, user: User) -> Optional[list[str]]:
    if getattr(user, "role", "") == "system_admin":
        return None
    owned = select(Project.id).where(Project.owner_id == user.id)
    member = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
    orgs = select(OrganizationMember.organization_id).where(
        OrganizationMember.user_id == user.id)
    org_projects = select(Project.id).where(Project.organization_id.in_(orgs))
    return list(db.execute(owned.union(member, org_projects)).scalars().all())


def my_tasks(db: Session, user: User, *, status: str = "", project_id: str = "",
             overdue: bool = False) -> list[dict]:
    stmt = (
        select(DocumentPlanItem, Project.name)
        .join(Project, Project.id == DocumentPlanItem.project_id)
        .where(DocumentPlanItem.owner_id == user.id)
    )
    if status:
        stmt = stmt.where(DocumentPlanItem.status == status)
    if project_id:
        stmt = stmt.where(DocumentPlanItem.project_id == project_id)
    if overdue:
        stmt = stmt.where(DocumentPlanItem.due_date.is_not(None),
                          DocumentPlanItem.due_date < date.today(),
                          DocumentPlanItem.status.not_in(DONE_STATUSES))
    accessible = _accessible_project_ids(db, user)
    if accessible is not None:
        stmt = stmt.where(DocumentPlanItem.project_id.in_(accessible))
    rows = db.execute(stmt.order_by(DocumentPlanItem.due_date.is_(None),
                                    DocumentPlanItem.due_date,
                                    DocumentPlanItem.created_at)).all()
    return [
        {
            "item_id": item.id,
            "plan_id": item.plan_id,
            "project_id": item.project_id,
            "project_name": project_name,
            "category_code": item.category_code,
            "category_name": item.category_name,
            "location_name": item.location_name,
            "template_code": item.template_code,
            "status": item.status,
            "source": item.source,
            "due_date": item.due_date,
            "required_qty": item.required_qty,
            "overdue": bool(item.due_date and item.due_date < date.today()
                            and item.status not in DONE_STATUSES),
        }
        for item, project_name in rows
    ]


# ---------------------------------------------------------------- 计划项 → 资料
def create_document_from_item(db: Session, user: User, request: Request, plan_id: str,
                              item_id: str, *, template_version_id: Optional[str] = None,
                              title: Optional[str] = None) -> dict:
    """由计划项生成资料，并把计划项、资料、变更日志串起来。

    模板版本优先使用请求显式传入的版本；否则按计划项的 `template_code` 解析
    该模板当前版本。生成后自动填充仅使用事实性字段（部位/目录/工序名），
    不写施工日期、检测结果、验收结论或签名。
    """
    from app.models.document import Document
    from app.models.template import Template, TemplateVersion
    from app.schemas.document import DocumentCreate
    from app.services import document_service
    from app.services.template_service import get_active_version

    plan = db.get(DocumentPlan, plan_id)
    if not plan:
        err(404, "PLAN_NOT_FOUND", "资料计划不存在")
    project = check_project_access(db, user, plan.project_id, "editor")
    check_project_writable(project, user)

    item = db.get(DocumentPlanItem, item_id)
    if not item or item.plan_id != plan.id:
        err(404, "PLAN_ITEM_NOT_FOUND", "计划项不存在")
    if item.document_id:
        err(409, "PLAN_ITEM_HAS_DOCUMENT", "该计划项已生成资料")
    if item.status in ("waived", "not_applicable"):
        err(409, "PLAN_ITEM_NOT_ACTIONABLE", "已豁免或不适用的计划项不能再生成资料")

    if template_version_id:
        ver = get_active_version(db, template_version_id)
    elif item.template_code:
        tpl = db.execute(
            select(Template).where(Template.template_code == item.template_code)
        ).scalars().first()
        ver = None
        if tpl and tpl.current_version:
            ver = db.execute(
                select(TemplateVersion).where(
                    TemplateVersion.template_id == tpl.id,
                    TemplateVersion.version == tpl.current_version,
                )
            ).scalars().first()
        if not ver:
            err(422, "TEMPLATE_VERSION_REQUIRED",
                "计划项未绑定可用的模板版本，请先选择模板")
    else:
        err(422, "TEMPLATE_VERSION_REQUIRED", "生成资料必须指定模板版本")

    process = db.get(ConstructionProcess, item.process_id) if item.process_id else None
    extra = {
        "plan.category_code": item.category_code,
        "plan.category_name": item.category_name,
        "plan.location_name": item.location_name,
        "plan.code": plan.code,
        "process.name": process.name if process else "",
        "process.stage": process.stage if process else "",
    }
    if title and title.strip():
        title = title.strip()
    else:
        title = item.category_name or item.category_code
        if item.location_name:
            title = f"{title}（{item.location_name}）"

    doc, _data = document_service.create_document(
        db, user, project,
        DocumentCreate(category_id=item.category_id, template_version_id=ver.id,
                       title=title[:255], structure_node_id=item.structure_node_id),
        request=request, autofill_extra=extra,
    )

    before = {"status": item.status, "document_id": None}
    item.document_id = doc.id
    item.status = "in_progress"
    doc.plan_item_id = item.id
    db.add(item)
    db.add(doc)
    db.add(PlanChangeLog(plan_id=plan.id, item_id=item.id, action="update",
                         reason="由计划项生成资料",
                         before=before,
                         after={"status": item.status, "document_id": doc.id},
                         actor_id=user.id))
    record_audit(db, request, "plan.item.create_document", "document_plan_item", item.id,
                 plan.project_id, {"plan_id": plan.id, "document_id": doc.id})
    db.commit()
    db.refresh(item)
    db.refresh(doc)
    return {
        "plan_id": plan.id,
        "item_id": item.id,
        "document_id": doc.id,
        "title": doc.title,
        "status": item.status,
        "document_status": doc.status,
    }
