"""资料质量检查引擎：统一规则、可持久化结果、可定位与可追溯。"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.document import Document, DocumentData, DocumentVersion
from app.models.product import QualityIssue, QualityRun
from app.models.project import Project
from app.models.template import TemplateVersion
from app.services.permission import check_project_access
from app.services.rule_service import validate_document_data

RULE_VERSION = "1.4.0"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

RULE_NAMES = {
    "required": "必填字段缺失", "number": "数值格式错误", "min": "数值低于下限",
    "max": "数值超出上限", "date": "日期格式错误", "options": "选项不合法",
    "pattern": "字段格式错误", "text_length": "字段长度超限", "business": "字段关联不一致",
    "formula_error": "公式计算错误", "cell": "单元格校验失败", "row": "行规则校验失败",
    "total": "合计校验失败", "date_logic": "日期逻辑错误",
    "relation_missing": "资料关联缺失", "duplicate_document": "重复资料",
    "template_outdated": "模板版本不匹配", "status_invalid": "资料状态不合法",
    "basic_info_conflict": "工程信息冲突", "project_info_conflict": "工程信息冲突",
}


def _issue_payload(project_id: str, run_id: str, doc: Document, severity: str,
                   code: str, field: str, message: str, suggestion: str = "") -> dict:
    return {
        "run_id": run_id, "project_id": project_id, "document_id": doc.id,
        "document_title": doc.title, "severity": severity, "rule_code": code,
        "rule_name": RULE_NAMES.get(code, code), "field": field or "",
        "message": message, "suggestion": suggestion, "rule_version": RULE_VERSION,
    }


def _parse_date(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d")
    except ValueError:
        return None


def _check_document(db: Session, project: Project, doc: Document,
                    title_counts: dict, run_id: str) -> list[dict]:
    out: list[dict] = []
    ver = db.get(TemplateVersion, doc.template_version_id) if doc.template_version_id else None
    data_row = db.execute(select(DocumentData).where(
        DocumentData.document_id == doc.id)).scalar_one_or_none()
    data = (data_row.data if data_row else {}) or {}
    cells = (data_row.cells if data_row else {}) or {}
    formula_results = (data_row.formula_results if data_row else {}) or {}
    formula_errors = (data_row.formula_errors if data_row else {}) or {}

    if ver:
        result = validate_document_data(ver, data, cells, formula_results, formula_errors)
        for issue in result.issues:
            code = issue.rule_type or "required"
            out.append(_issue_payload(
                project.id, run_id, doc, issue.severity, code, issue.field,
                issue.message,
                "请补齐或修正该字段后重新检查" if issue.severity == "error" else "建议核对后修正"))
    else:
        out.append(_issue_payload(project.id, run_id, doc, "error", "template_outdated",
                                  "", "资料未绑定有效模板版本", "请重新选择模板版本"))

    # 日期逻辑：开始日期不得晚于结束日期
    for start_key in ("start_date", "begin_date", "开工日期"):
        for end_key in ("end_date", "finish_date", "竣工日期"):
            start, end = _parse_date(data.get(start_key)), _parse_date(data.get(end_key))
            if start and end and start > end:
                out.append(_issue_payload(project.id, run_id, doc, "error", "date_logic",
                                          start_key, "开始日期晚于结束日期", "请调整日期顺序"))

    # 资料关联缺失/跨项目
    for key in ("related_document_id", "relation_document_id"):
        rid = data.get(key)
        if rid:
            related = db.get(Document, str(rid))
            if related is None or related.project_id != project.id:
                out.append(_issue_payload(project.id, run_id, doc, "error", "relation_missing",
                                          key, "关联资料不存在或不属于当前工程", "请重新选择关联资料"))

    # 模板版本漂移
    if ver and doc.template_id:
        latest = db.execute(select(func.max(TemplateVersion.version)).where(
            TemplateVersion.template_id == doc.template_id,
            TemplateVersion.status.in_(["published", "active"]))).scalar_one()
        if latest and ver.version < latest:
            out.append(_issue_payload(project.id, run_id, doc, "warning", "template_outdated",
                                      "", f"资料使用模板 V{ver.version}，当前已发布 V{latest}",
                                      "如需采用新模板，请通过资料迁移流程处理"))

    # 重复资料（同工程、同模板、同标题，排除自身）
    key = (doc.template_id, doc.category_id, (doc.title or "").strip())
    if title_counts.get(key, 0) > 1:
        out.append(_issue_payload(project.id, run_id, doc, "warning", "duplicate_document",
                                  "", f"同工程存在 {title_counts[key]} 份同模板同标题资料",
                                  "请确认是否重复创建，必要时合并或重命名"))

    # 状态合法性
    if doc.status == "completed":
        count = db.execute(select(func.count(DocumentVersion.id)).where(
            DocumentVersion.document_id == doc.id)).scalar_one()
        if count == 0:
            out.append(_issue_payload(project.id, run_id, doc, "error", "status_invalid",
                                      "", "资料标记为已完成但没有保存版本", "请补充资料内容并保存"))

    # 工程基础信息冲突
    basic = project.basic_info or {}
    for key in ("project_name", "project_code", "engineering_name", "builder_name"):
        left = str(basic.get(key) or "").strip()
        right = str(data.get(key) or "").strip()
        if left and right and left != right:
            out.append(_issue_payload(project.id, run_id, doc, "warning", "basic_info_conflict",
                                      key, f"资料填写「{right}」与工程档案「{left}」不一致",
                                      "请核对工程基础信息后统一"))
    return out


def run_check(db: Session, user, project_id: str, *, document_ids: list[str] | None = None,
              category_id: str | None = None, request=None) -> QualityRun:
    project = check_project_access(db, user, project_id)
    query = select(Document).where(Document.project_id == project_id)
    if document_ids:
        query = query.where(Document.id.in_(document_ids[:500]))
    if category_id:
        query = query.where(Document.category_id == category_id)
    docs = db.execute(query.order_by(Document.title)).scalars().all()
    if document_ids and len(docs) != len(set(document_ids)):
        err(404, "DOCUMENT_NOT_FOUND", "部分资料不存在或不属于当前工程")
    if not docs:
        err(422, "NOTHING_TO_CHECK", "当前范围没有可检查的资料")

    scope = "document" if document_ids and len(document_ids) == 1 else "project"
    run = QualityRun(project_id=project_id, document_id=docs[0].id if scope == "document" else None,
                     scope=scope, status="running", rule_version=RULE_VERSION,
                     created_by=user.id, checked_count=len(docs), summary={})
    db.add(run)
    db.flush()

    all_docs = db.execute(select(Document).where(Document.project_id == project_id)).scalars().all()
    title_counts = defaultdict(int)
    for d in all_docs:
        title_counts[(d.template_id, d.category_id, (d.title or "").strip())] += 1

    payloads = []
    for doc in docs:
        payloads.extend(_check_document(db, project, doc, title_counts, run.id))

    counts = {"error": 0, "warning": 0, "info": 0}
    by_rule: dict[str, int] = defaultdict(int)
    for p in payloads:
        counts[p["severity"]] = counts.get(p["severity"], 0) + 1
        by_rule[p["rule_code"]] += 1
        db.add(QualityIssue(**p, status="open"))
    run.error_count = counts["error"]
    run.warning_count = counts["warning"]
    run.info_count = counts["info"]
    run.status = "completed"
    run.finished_at = utcnow()
    run.summary = {"by_rule": dict(by_rule), "by_severity": counts,
                   "documents_with_issues": len({p["document_id"] for p in payloads})}
    db.add(run)
    record_audit(db, request, "quality.check", "project", project_id, project_id,
                 {"run_id": run.id, "documents": len(docs), "errors": counts["error"],
                  "warnings": counts["warning"]})
    db.commit()
    db.refresh(run)
    return run


def list_runs(db: Session, user, project_id: str, limit: int = 20) -> list[QualityRun]:
    check_project_access(db, user, project_id, "viewer")
    return list(db.execute(select(QualityRun).where(
        QualityRun.project_id == project_id).order_by(
        QualityRun.created_at.desc()).limit(min(limit, 100))).scalars().all())


def get_run(db: Session, user, project_id: str, run_id: str) -> tuple[QualityRun, list[QualityIssue]]:
    check_project_access(db, user, project_id, "viewer")
    run = db.get(QualityRun, run_id)
    if not run or run.project_id != project_id:
        err(404, "QUALITY_RUN_NOT_FOUND", "检查记录不存在")
    issues = db.execute(select(QualityIssue).where(QualityIssue.run_id == run_id).order_by(
        QualityIssue.severity, QualityIssue.document_title)).scalars().all()
    return run, list(issues)


def list_issues(db: Session, user, project_id: str, *, severity: str = "",
                status: str = "", document_id: str = "", limit: int = 200) -> list[QualityIssue]:
    check_project_access(db, user, project_id, "viewer")
    query = select(QualityIssue).where(QualityIssue.project_id == project_id)
    if severity:
        query = query.where(QualityIssue.severity == severity)
    if status:
        query = query.where(QualityIssue.status == status)
    if document_id:
        query = query.where(QualityIssue.document_id == document_id)
    return list(db.execute(query.order_by(QualityIssue.created_at.desc()).limit(min(limit, 500))).scalars().all())


def resolve_issue(db: Session, user, project_id: str, issue_id: str, request=None) -> QualityIssue:
    check_project_access(db, user, project_id, "editor")
    issue = db.get(QualityIssue, issue_id)
    if not issue or issue.project_id != project_id:
        err(404, "QUALITY_ISSUE_NOT_FOUND", "质量问题不存在")
    issue.status = "resolved"
    issue.resolved_by = user.id
    issue.resolved_at = utcnow()
    db.add(issue)
    record_audit(db, request, "quality.issue_resolve", "quality_issue", issue.id, project_id,
                 {"rule_code": issue.rule_code})
    db.commit()
    db.refresh(issue)
    return issue


def project_summary(db: Session, user, project_id: str) -> dict:
    check_project_access(db, user, project_id, "viewer")
    open_counts = dict(db.execute(
        select(QualityIssue.severity, func.count(QualityIssue.id)).where(
            QualityIssue.project_id == project_id, QualityIssue.status == "open"
        ).group_by(QualityIssue.severity)).all())
    rule_counts = dict(db.execute(
        select(QualityIssue.rule_code, func.count(QualityIssue.id)).where(
            QualityIssue.project_id == project_id, QualityIssue.status == "open"
        ).group_by(QualityIssue.rule_code)).all())
    latest = db.execute(select(QualityRun).where(
        QualityRun.project_id == project_id).order_by(QualityRun.created_at.desc()).limit(1)).scalar_one_or_none()
    return {"open": {"error": open_counts.get("error", 0), "warning": open_counts.get("warning", 0),
                     "info": open_counts.get("info", 0)},
            "by_rule": rule_counts,
            "latest_run": latest, "rule_version": RULE_VERSION}
