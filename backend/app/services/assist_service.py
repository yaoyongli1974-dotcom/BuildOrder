"""v2.0 P6：AI 辅助服务（规则推导版）。

设计约束：
1. 不调用外部模型，不产生任何“创造性”内容；所有结论都可由规则与数据复核。
2. 每条输出带 `source='rules'` 与 `basis`（规则版本 / 数据来源），便于审计。
3. 不写施工日期、检测结果、验收结论、签名签章等法定事实字段。
"""
from datetime import date
from typing import Optional

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import err
from app.models.ai_governance import StandardClause
from app.models.plan import DocumentPlanItem
from app.models.product import QualityIssue
from app.models.project import Project
from app.models.template import Template
from app.models.user import User
from app.services import ai_billing_service, completeness_service
from app.services.organization_service import check_org_access
from app.services.permission import check_project_access

SOURCE = "rules"
DONE_STATUSES = ("approved", "waived", "not_applicable")
EXPLAIN = {
    "plan_missing": (
        "该计划项尚无通过审核的资料，台账上仍计为未完成。",
        "从计划项一键编制资料，编制完成后提交审核；若确实不需要，走豁免并填写原因。",
    ),
    "unscheduled_document": (
        "该资料不在任何计划项内，属于计划外资料，无法进入台账口径。",
        "确认是否计划外补做；若是，补入对应目录的计划项，否则归档到合适的目录。",
    ),
    "broken_link": (
        "存在必填关联，但关联的目标资料缺失或尚未通过审核。",
        "补齐并审核前置资料，或经技术负责人确认后解除该必填关联。",
    ),
    "consistency_conflict": (
        "资料的施工部位与所属计划项部位不一致，台账与组卷会归错位置。",
        "把资料调整到计划项对应部位，或修正计划项部位后重新生成。",
    ),
}
DISCLAIMER = (
    "以下为标准条文原文摘录及其出处，供人工查阅；不构成合规结论，"
    "也不替代项目所在地主管部门的正式文件。"
)


def _project(db: Session, user: User, project_id: str) -> Project:
    return check_project_access(db, user, project_id, "viewer")


# ---------------------------------------------------------------- 模板推荐
def _score_template(tpl: Template, item: DocumentPlanItem, professional: str) -> tuple[int, str]:
    score = 0
    reasons: list[str] = []
    if professional and tpl.professional_type == professional:
        score += 3
        reasons.append("专业一致")
    hay = " ".join(filter(None, [tpl.template_name, tpl.document_type, tpl.document_category, tpl.category]))
    name = item.category_name or ""
    if name and name in hay:
        score += 3
        reasons.append("名称匹配")
    elif item.category_code and item.category_code in hay:
        score += 2
        reasons.append("目录编码匹配")
    if tpl.standard_id and item.attributes and item.attributes.get("standard_id") == tpl.standard_id:
        score += 2
        reasons.append("标准一致")
    return score, "、".join(reasons)


def template_recommendations(db: Session, user: User, project_id: str,
                             *, plan_id: Optional[str] = None) -> dict:
    project = _project(db, user, project_id)
    stmt = select(DocumentPlanItem).where(DocumentPlanItem.project_id == project_id)
    if plan_id:
        stmt = stmt.where(DocumentPlanItem.plan_id == plan_id)
    items = list(db.execute(stmt.order_by(DocumentPlanItem.sort_order)).scalars().all())

    templates = list(db.execute(
        select(Template).where(Template.status != "archived")
    ).scalars().all())
    codes = {t.template_code for t in templates}

    out = []
    for item in items:
        needs = not item.template_code or item.template_code not in codes
        if not needs:
            continue
        scored = []
        for tpl in templates:
            score, reason = _score_template(tpl, item, project.professional_category or "")
            if score > 0:
                scored.append((score, reason, tpl))
        scored.sort(key=lambda x: (-x[0], x[2].template_code))
        out.append({
            "plan_item_id": item.id,
            "category_code": item.category_code,
            "category_name": item.category_name,
            "current_template_code": item.template_code or "",
            "candidates": [
                {"template_code": t.template_code, "template_name": t.template_name,
                 "score": s, "match_reason": r}
                for s, r, t in scored[:3]
            ],
            "note": "" if scored else "模板库无匹配项，需先创建或关联模板",
        })
    return {"source": SOURCE, "project_id": project_id, "total": len(out), "items": out}


# ---------------------------------------------------------------- 缺项/冲突解释
def _explain(db: Session, user: User, project_id: str, *, plan_id: Optional[str],
             only: Optional[set[str]] = None) -> dict:
    run = completeness_service.check_completeness(db, user, project_id, plan_id=plan_id)
    issues = list(db.execute(
        select(QualityIssue).where(QualityIssue.run_id == run.id)
        .order_by(QualityIssue.created_at)
    ).scalars().all())

    items = []
    for issue in issues:
        if only and issue.rule_code not in only:
            continue
        text, action = EXPLAIN.get(issue.rule_code, (issue.message, "人工核查"))
        items.append({
            "rule_code": issue.rule_code,
            "document_id": issue.document_id,
            "document_title": issue.document_title,
            "category_code": None,
            "location_name": None,
            "explanation": text,
            "action": action,
            "basis": f"completeness v{run.rule_version} / {issue.rule_code}",
        })
    return {
        "source": SOURCE,
        "project_id": project_id,
        "run_id": run.id,
        "rule_version": run.rule_version,
        "total": len(items),
        "items": items,
    }


def missing_explanations(db: Session, user: User, project_id: str,
                         *, plan_id: Optional[str] = None) -> dict:
    return _explain(db, user, project_id, plan_id=plan_id)


def conflict_explanations(db: Session, user: User, project_id: str,
                          *, plan_id: Optional[str] = None) -> dict:
    return _explain(db, user, project_id, plan_id=plan_id,
                    only={"consistency_conflict", "broken_link"})


# ---------------------------------------------------------------- 条文查询
def query_clauses(db: Session, user: User, project_id: str, *,
                  code: Optional[str] = None, clause_no: Optional[str] = None,
                  q: Optional[str] = None, limit: int = 20) -> dict:
    _project(db, user, project_id)
    stmt = select(StandardClause)
    if code:
        stmt = stmt.where(StandardClause.code == code)
    if clause_no:
        stmt = stmt.where(StandardClause.clause_no == clause_no)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(StandardClause.title.ilike(like) | StandardClause.content.ilike(like))
    rows = list(db.execute(
        stmt.order_by(StandardClause.code, StandardClause.clause_no).limit(min(max(limit, 1), 100))
    ).scalars().all())
    if (code or clause_no) and not rows:
        err(404, "CLAUSE_NOT_FOUND", "未找到对应标准条文；请先导入条文库")
    return {
        "source": SOURCE,
        "disclaimer": DISCLAIMER,
        "total": len(rows),
        "items": [
            {"code": r.code, "clause_no": r.clause_no, "title": r.title, "content": r.content,
             "source_document": r.source_document, "source_url": r.source_url or "",
             "version": r.version or ""}
            for r in rows
        ],
    }


# ---------------------------------------------------------------- 企业多项目视图
def portfolio(db: Session, user: User, organization_id: str) -> dict:
    check_org_access(db, user, organization_id, "viewer")
    projects = list(db.execute(
        select(Project).where(Project.organization_id == organization_id)
        .order_by(Project.created_at.desc()).limit(100)
    ).scalars().all())

    today = date.today()
    rows = []
    total_items = done_items = 0
    for project in projects:
        total = db.execute(
            select(func.count(DocumentPlanItem.id))
            .where(DocumentPlanItem.project_id == project.id)
        ).scalar() or 0
        if not total:
            continue
        done = db.execute(
            select(func.count(DocumentPlanItem.id)).where(
                DocumentPlanItem.project_id == project.id,
                DocumentPlanItem.status.in_(DONE_STATUSES),
            )
        ).scalar() or 0
        overdue = db.execute(
            select(func.count(DocumentPlanItem.id)).where(
                DocumentPlanItem.project_id == project.id,
                DocumentPlanItem.status.notin_(DONE_STATUSES),
                DocumentPlanItem.due_date.is_not(None),
                DocumentPlanItem.due_date < today,
            )
        ).scalar() or 0
        total_items += total
        done_items += done
        rows.append({
            "project_id": project.id,
            "name": project.name,
            "code": project.code,
            "status": project.status,
            "total": int(total),
            "done": int(done),
            "completion_rate": round(int(done) / int(total), 4),
            "overdue": int(overdue),
        })
    return {
        "source": SOURCE,
        "organization_id": organization_id,
        "project_count": len(rows),
        "total_items": total_items,
        "done_items": done_items,
        "completion_rate": round(done_items / total_items, 4) if total_items else 0.0,
        "projects": rows,
    }


# ---------------------------------------------------------------- 用量
def usage(db: Session, user: User, project_id: Optional[str]) -> dict:
    org_id = None
    if project_id:
        project = _project(db, user, project_id)
        org_id = project.organization_id
    budgets = ai_billing_service.budget_usage(db, user_id=user.id, organization_id=org_id)
    summary = ai_billing_service.usage_summary(db, user_id=user.id, organization_id=org_id)
    return {"budgets": budgets, "usage": summary}
