"""工程工作台真实统计：所有数字来自数据库，不使用前端硬编码。"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.document import Document, DocumentCategory
from app.models.product import ProjectCatalog, QualityIssue, QualityRun
from app.models.project import ProjectMember
from app.models.user import User
from app.services.catalog_service import project_catalog
from app.services.permission import check_project_access

STATUS_LABELS = {"draft": "待编制", "editing": "编制中", "completed": "已完成", "archived": "已归档"}


def build_workbench(db: Session, user, project_id: str) -> dict:
    project = check_project_access(db, user, project_id)
    rows = db.execute(select(Document).where(Document.project_id == project_id)).scalars().all()
    status_counts = {key: 0 for key in STATUS_LABELS}
    for doc in rows:
        status_counts[doc.status] = status_counts.get(doc.status, 0) + 1
    total = len(rows)
    completed = status_counts.get("completed", 0)
    completion_rate = round(completed * 100 / total, 1) if total else 0.0

    categories = db.execute(select(DocumentCategory).where(
        DocumentCategory.project_id == project_id).order_by(
        DocumentCategory.sort_order, DocumentCategory.name)).scalars().all()
    cat_stats: dict[str, dict] = {}
    for cat in categories:
        cat_stats[cat.id] = {
            "id": cat.id, "name": cat.name, "code": cat.code,
            "parent_id": cat.parent_id, "total": 0, "completed": 0, "pending": 0,
        }
    for doc in rows:
        if doc.category_id and doc.category_id in cat_stats:
            item = cat_stats[doc.category_id]
            item["total"] += 1
            if doc.status == "completed":
                item["completed"] += 1
            else:
                item["pending"] += 1
    for item in cat_stats.values():
        item["completion_rate"] = round(item["completed"] * 100 / item["total"], 1) if item["total"] else 0.0

    member_rows = db.execute(
        select(ProjectMember, User).join(User, User.id == ProjectMember.user_id).where(
            ProjectMember.project_id == project_id)).all()
    members = [{
        "id": m.id, "user_id": m.user_id, "role": m.role,
        "username": u.username, "full_name": u.full_name, "email": u.email,
        "permissions": m.permissions or {},
    } for m, u in member_rows]

    pending_docs = [d for d in rows if d.status in {"draft", "editing"}]
    pending_docs.sort(key=lambda d: d.updated_at, reverse=True)
    todos = [{
        "document_id": d.id, "title": d.title, "status": d.status,
        "updated_at": d.updated_at, "reason": STATUS_LABELS.get(d.status, d.status),
    } for d in pending_docs[:20]]

    audit_rows = db.execute(select(AuditLog).where(
        AuditLog.project_id == project_id).order_by(AuditLog.created_at.desc()).limit(10)).scalars().all()
    recent = [{
        "id": a.id, "action": a.action, "actor_name": a.actor_name,
        "target_type": a.target_type, "target_id": a.target_id,
        "summary": a.summary or {}, "created_at": a.created_at,
    } for a in audit_rows]

    latest_run = db.execute(select(QualityRun).where(
        QualityRun.project_id == project_id, QualityRun.scope == "project"
    ).order_by(QualityRun.created_at.desc()).limit(1)).scalar_one_or_none()
    open_counts = dict(db.execute(
        select(QualityIssue.severity, func.count(QualityIssue.id)).where(
            QualityIssue.project_id == project_id, QualityIssue.status == "open"
        ).group_by(QualityIssue.severity)).all())
    quality = {
        "latest_run": {
            "id": latest_run.id, "created_at": latest_run.created_at,
            "status": latest_run.status, "error_count": latest_run.error_count,
            "warning_count": latest_run.warning_count, "info_count": latest_run.info_count,
            "rule_version": latest_run.rule_version,
        } if latest_run else None,
        "open_issues": {"error": open_counts.get("error", 0),
                        "warning": open_counts.get("warning", 0),
                        "info": open_counts.get("info", 0)},
    }

    link = project_catalog(db, project_id)
    basic = project.basic_info or {}
    stage = str(basic.get("stage") or basic.get("construction_stage") or "")
    return {
        "project_id": project.id, "name": project.name, "code": project.code,
        "status": project.status, "stage": stage,
        "project_type": project.project_type, "basic_info": basic,
        "units": {
            "build_unit": project.build_unit, "construction_unit": project.construction_unit,
            "supervision_unit": project.supervision_unit, "design_unit": project.design_unit,
            "survey_unit": project.survey_unit, "project_manager": project.project_manager,
            "address": project.address, "start_date": project.start_date,
            "planned_end_date": project.planned_end_date,
            "building_area": project.building_area, "floors": project.floors,
        },
        "totals": {"documents": total, "completed": completed,
                   "pending": status_counts.get("draft", 0) + status_counts.get("editing", 0),
                   "members": len(members), "categories": len(categories)},
        "status_counts": status_counts, "completion_rate": completion_rate,
        "categories": sorted(cat_stats.values(), key=lambda x: (x["parent_id"] or "", x["name"])),
        "members": members, "todos": todos, "recent_activity": recent, "quality": quality,
        "catalog": {
            "catalog_code": link.catalog_code, "catalog_version": link.catalog_version,
            "applied_at": link.updated_at, "applied_by": link.applied_by,
            "node_count": len(link.snapshot or []),
        } if link else None,
    }


def template_usage(db: Session, user, project_id: str) -> list[dict]:
    check_project_access(db, user, project_id)
    rows = db.execute(
        select(Document.template_id, Document.template_version_id, func.count(Document.id))
        .where(Document.project_id == project_id)
        .group_by(Document.template_id, Document.template_version_id)).all()
    return [{"template_id": t, "template_version_id": v, "document_count": c}
            for t, v, c in rows]
