"""v2.0 P3：资料完整性检查。

与 `quality_service`（字段级/表格级校验）互补：本服务回答“该做的资料做了没有、
关联是否成立、计划与资料是否一致”，问题同样落在 `quality_runs` / `quality_issues`，
前端可复用“质量检查”页的问题列表。

规则（rule_version=2.0.0）：
- plan_missing        error    计划项未豁免但没有已完成资料
- unscheduled_document info    有资料但没有对应计划项（计划外资料）
- broken_link         warning  必填关联指向的资料不存在或尚未完成
- consistency_conflict warning 资料部位与计划项部位不一致
"""
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.document import Document, DocumentRelation
from app.models.plan import DocumentPlan, DocumentPlanItem
from app.models.product import QualityIssue, QualityRun
from app.services.permission import check_project_access

RULE_VERSION = "2.0.0"

# 计划项未完成（仍算缺项）的状态
OPEN_ITEM_STATUSES = ("pending", "in_progress", "submitted")
# 资料算“已完成”的状态（Phase 4 引入审核后，approved 亦计入）
SATISFIED_DOCUMENT_STATUSES = ("completed", "archived")


def _issue(run_id: str, project_id: str, *, severity: str, rule_code: str, rule_name: str,
           message: str, suggestion: str = "", document_id: str | None = None,
           document_title: str = "", field: str = "") -> dict:
    return {
        "run_id": run_id, "project_id": project_id, "document_id": document_id,
        "document_title": document_title, "severity": severity,
        "rule_code": rule_code, "rule_name": rule_name, "field": field,
        "message": message, "suggestion": suggestion, "rule_version": RULE_VERSION,
    }


def check_completeness(db: Session, user, project_id: str, *, plan_id: str | None = None,
                       request=None) -> QualityRun:
    check_project_access(db, user, project_id)

    items = list(db.execute(
        select(DocumentPlanItem).where(DocumentPlanItem.project_id == project_id)
        .order_by(DocumentPlanItem.sort_order, DocumentPlanItem.created_at)
    ).scalars().all())
    if plan_id:
        plan = db.get(DocumentPlan, plan_id)
        if not plan or plan.project_id != project_id:
            err(404, "PLAN_NOT_FOUND", "资料计划不存在")
        items = [i for i in items if i.plan_id == plan_id]

    docs = list(db.execute(
        select(Document).where(Document.project_id == project_id)
    ).scalars().all())
    by_id = {d.id: d for d in docs}
    plan_satisfied_ids = {i.document_id for i in items if i.document_id and i.document_id in by_id}

    run = QualityRun(project_id=project_id, document_id=None, scope="project",
                     status="running", rule_version=RULE_VERSION, created_by=user.id,
                     checked_count=len(docs), summary={})
    db.add(run)
    db.flush()

    payloads: list[dict] = []

    # 1. 计划缺项
    for item in items:
        if item.status not in OPEN_ITEM_STATUSES:
            continue
        doc = by_id.get(item.document_id) if item.document_id else None
        if doc and doc.status in SATISFIED_DOCUMENT_STATUSES:
            continue
        label = item.category_name or item.category_code
        location = f"（{item.location_name}）" if item.location_name else ""
        payloads.append(_issue(
            run.id, project_id, severity="error", rule_code="plan_missing",
            rule_name="计划资料缺失",
            message=f"计划项「{label}{location}」尚未形成已完成资料",
            suggestion="从计划项生成资料，或经审批后豁免该计划项",
            document_id=doc.id if doc else None,
            document_title=doc.title if doc else "",
            field=item.category_code,
        ))

    # 2. 计划外资料
    for doc in docs:
        if doc.id in plan_satisfied_ids:
            continue
        if doc.plan_item_id:
            continue
        payloads.append(_issue(
            run.id, project_id, severity="info", rule_code="unscheduled_document",
            rule_name="计划外资料",
            message="该资料没有对应的资料计划项",
            suggestion="确认是否应纳入计划；确需保留可标记为计划外资料",
            document_id=doc.id, document_title=doc.title, field="plan_item_id",
        ))

    # 3. 必填关联未成立
    required_relations = list(db.execute(
        select(DocumentRelation).where(
            DocumentRelation.required.is_(True),
            DocumentRelation.from_document_id.in_([d.id for d in docs]) if docs else False,
        )
    ).scalars().all()) if docs else []
    for rel in required_relations:
        target = by_id.get(rel.to_document_id)
        source = by_id.get(rel.from_document_id)
        if target is None:
            payloads.append(_issue(
                run.id, project_id, severity="warning", rule_code="broken_link",
                rule_name="必填关联缺失",
                message="必填关联指向的资料不存在或已被删除",
                suggestion="解除该关联，或重新关联有效资料",
                document_id=source.id if source else None,
                document_title=source.title if source else "",
                field=rel.relation_code or rel.relation_type,
            ))
            continue
        if target.status not in SATISFIED_DOCUMENT_STATUSES:
            payloads.append(_issue(
                run.id, project_id, severity="warning", rule_code="broken_link",
                rule_name="必填关联资料未完成",
                message=f"必填关联资料《{target.title}》尚未完成",
                suggestion="先完成被关联资料，或在确认后解除必填标记",
                document_id=source.id if source else None,
                document_title=source.title if source else target.title,
                field=rel.relation_code or rel.relation_type,
            ))

    # 4. 计划与资料部位不一致
    item_by_doc = {i.document_id: i for i in items if i.document_id}
    for doc in docs:
        item = item_by_doc.get(doc.id)
        if not item or not item.structure_node_id:
            continue
        if doc.structure_node_id != item.structure_node_id:
            payloads.append(_issue(
                run.id, project_id, severity="warning", rule_code="consistency_conflict",
                rule_name="部位不一致",
                message=(f"资料部位与计划项部位不一致：计划「{item.location_name}」"
                         f"，资料节点 {doc.structure_node_id or '未设置'}"),
                suggestion="在资料编辑页更正施工部位，或调整计划项部位",
                document_id=doc.id, document_title=doc.title, field="structure_node_id",
            ))

    counts = {"error": 0, "warning": 0, "info": 0}
    by_rule: dict[str, int] = defaultdict(int)
    for payload in payloads:
        counts[payload["severity"]] += 1
        by_rule[payload["rule_code"]] += 1
        db.add(QualityIssue(**payload, status="open"))

    run.error_count = counts["error"]
    run.warning_count = counts["warning"]
    run.info_count = counts["info"]
    run.status = "completed"
    run.finished_at = utcnow()
    run.summary = {
        "kind": "completeness",
        "plan_id": plan_id,
        "plan_items": len(items),
        "documents": len(docs),
        "by_rule": dict(by_rule),
        "by_severity": counts,
    }
    db.add(run)
    record_audit(db, request, "completeness.check", "project", project_id, project_id,
                 {"run_id": run.id, "plan_items": len(items), "errors": counts["error"],
                  "warnings": counts["warning"], "infos": counts["info"]})
    db.commit()
    db.refresh(run)
    return run
