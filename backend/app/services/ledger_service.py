"""v2.0 P5：资料台账服务。

台账是「计划项 × 执行结果」的多维视图，不是新的事实表：
- 一行 = 一个计划项（目录 × 部位），附带资料与审核状态；
- 矩阵 = 目录（行）× 部位（列），单元格给出应做/已完成；
- 缺项 = 未达完成口径的计划项，可导出 CSV。

完成口径与 Phase 2 一致：`approved` / `waived` / `not_applicable` 视为完成。
资料已编制（`completed`/`archived`）但未通过审核的，只算「待审核」，不算完成。
"""
import csv
import io
from datetime import date
from typing import Optional

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.errors import err
from app.models.document import Document
from app.models.plan import DocumentPlan, DocumentPlanItem
from app.models.user import User
from app.services.permission import check_project_access

DONE_STATUSES = ("approved", "waived", "not_applicable")
READY_DOCUMENT_STATUSES = ("completed", "archived")
STATUS_LABELS = {
    "pending": "待编制",
    "in_progress": "编制中",
    "submitted": "待审核",
    "approved": "已通过",
    "waived": "已豁免",
    "not_applicable": "不适用",
}
SOURCE_LABELS = {"catalog": "目录", "process": "工序", "manual": "手工"}


def _plan(db: Session, user: User, project_id: str, plan_id: Optional[str]) -> Optional[DocumentPlan]:
    if not plan_id:
        return None
    row = db.get(DocumentPlan, plan_id)
    if not row or row.project_id != project_id:
        err(404, "PLAN_NOT_FOUND", "资料计划不存在")
    return row


def _rows(db: Session, project_id: str, plan_id: Optional[str], *,
          status: Optional[str] = None, category_code: Optional[str] = None,
          keyword: Optional[str] = None) -> list[dict]:
    stmt = select(DocumentPlanItem).where(DocumentPlanItem.project_id == project_id)
    if plan_id:
        stmt = stmt.where(DocumentPlanItem.plan_id == plan_id)
    if status:
        stmt = stmt.where(DocumentPlanItem.status == status)
    if category_code:
        stmt = stmt.where(DocumentPlanItem.category_code == category_code)
    items = list(db.execute(
        stmt.order_by(DocumentPlanItem.category_code, DocumentPlanItem.location_name,
                      DocumentPlanItem.sort_order)
    ).scalars().all())
    if keyword:
        kw = keyword.strip()
        items = [i for i in items if kw in (i.category_name or "") or kw in (i.location_name or "")
                 or kw in (i.category_code or "")]
    doc_ids = [i.document_id for i in items if i.document_id]
    docs = {}
    if doc_ids:
        docs = {d.id: d for d in db.execute(
            select(Document).where(Document.id.in_(doc_ids))
        ).scalars().all()}
    today = date.today()
    rows = []
    for item in items:
        doc = docs.get(item.document_id) if item.document_id else None
        overdue = bool(item.due_date and item.due_date < today
                       and item.status not in DONE_STATUSES)
        rows.append({
            "item_id": item.id,
            "plan_id": item.plan_id,
            "category_code": item.category_code,
            "category_name": item.category_name,
            "location_key": item.location_key,
            "location_name": item.location_name,
            "status": item.status,
            "status_label": STATUS_LABELS.get(item.status, item.status),
            "source": item.source,
            "source_label": SOURCE_LABELS.get(item.source, item.source),
            "required_qty": item.required_qty,
            "document_id": item.document_id,
            "document_title": doc.title if doc else "",
            "document_status": doc.status if doc else "",
            "owner_id": item.owner_id,
            "due_date": item.due_date.isoformat() if item.due_date else "",
            "overdue": overdue,
        })
    return rows


def build_ledger(db: Session, user: User, project_id: str, *, plan_id: Optional[str] = None,
                 status: Optional[str] = None, category_code: Optional[str] = None,
                 keyword: Optional[str] = None, request: Optional[Request] = None) -> dict:
    check_project_access(db, user, project_id)
    plan = _plan(db, user, project_id, plan_id)
    if plan is None and plan_id is None:
        # 未指定计划时，以项目当前活动计划（最高版本）为台账口径
        plan = db.execute(
            select(DocumentPlan).where(
                DocumentPlan.project_id == project_id,
                DocumentPlan.status == "active",
            ).order_by(DocumentPlan.version.desc())
        ).scalars().first()
    rows = _rows(db, project_id, plan.id if plan else None, status=status,
                 category_code=category_code, keyword=keyword)

    by_status: dict[str, int] = {}
    by_source: dict[str, int] = {}
    by_owner: dict[str, int] = {}
    overdue = 0
    for row in rows:
        by_status[row["status"]] = by_status.get(row["status"], 0) + 1
        by_source[row["source"]] = by_source.get(row["source"], 0) + 1
        if row["owner_id"]:
            by_owner[row["owner_id"]] = by_owner.get(row["owner_id"], 0) + 1
        if row["overdue"]:
            overdue += 1
    total = len(rows)
    done = sum(1 for r in rows if r["status"] in DONE_STATUSES)
    summary = {
        "total": total,
        "done": done,
        "completion_rate": round(done / total, 4) if total else 0.0,
        "overdue": overdue,
        "by_status": by_status,
        "by_source": by_source,
        "by_owner": by_owner,
        "plan_id": plan.id if plan else None,
        "plan_code": plan.code if plan else "",
        "plan_version": plan.version if plan else None,
    }
    matrix = _matrix(rows)
    if request is not None:
        record_audit(db, request, "ledger.view", "project", project_id, project_id,
                     {"plan_id": plan.id if plan else None, "total": total, "done": done})
        db.commit()
    return {"plan_id": plan.id if plan else None, "summary": summary, "rows": rows,
            "matrix": matrix}


def _matrix(rows: list[dict]) -> dict:
    """目录 × 部位矩阵。部位顺序按首次出现（已按 location_name 排序）。"""
    locations: list[str] = []
    categories: dict[str, dict] = {}
    for row in rows:
        name = row["location_name"] or "（未指定部位）"
        if name not in locations:
            locations.append(name)
        cat = categories.setdefault(row["category_code"], {
            "code": row["category_code"], "name": row["category_name"], "cells": {},
            "total": 0, "done": 0,
        })
        cell = cat["cells"].setdefault(name, {"total": 0, "done": 0, "statuses": []})
        cell["total"] += 1
        cell["statuses"].append(row["status"])
        cat["total"] += 1
        if row["status"] in DONE_STATUSES:
            cell["done"] += 1
            cat["done"] += 1
    return {"locations": locations,
            "categories": list(categories.values())}


def missing_items(db: Session, user: User, project_id: str, *,
                  plan_id: Optional[str] = None) -> dict:
    check_project_access(db, user, project_id)
    plan = _plan(db, user, project_id, plan_id)
    rows = _rows(db, project_id, plan.id if plan else None)
    missing = [r for r in rows if r["status"] not in DONE_STATUSES]
    return {"total": len(missing), "items": missing}


def missing_csv(db: Session, user: User, project_id: str, *,
                plan_id: Optional[str] = None) -> str:
    data = missing_items(db, user, project_id, plan_id=plan_id)
    buffer = io.StringIO()
    buffer.write("\ufeff")
    writer = csv.writer(buffer)
    writer.writerow(["目录编码", "资料名称", "施工部位", "应做份数", "状态",
                     "来源", "负责人", "截止日期", "是否逾期"])
    for row in data["items"]:
        writer.writerow([
            row["category_code"], row["category_name"], row["location_name"],
            row["required_qty"], row["status_label"], row["source_label"],
            row["owner_id"] or "", row["due_date"], "是" if row["overdue"] else "否",
        ])
    return buffer.getvalue()
