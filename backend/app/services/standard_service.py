"""地区/专业标准与标准包服务（v2.0 P1）。

原则：
- 标准是事实主数据，只有 system_admin 可维护；核实状态未经核实时必须显式标注。
- 标准包按 code + version 不可变发布；新版本发布时旧版本归档。
- 工程绑定标准包是「可选」能力，历史工程保持空值不受影响。
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.base import utcnow
from app.core.errors import err
from app.models.project import Project
from app.models.standard import (
    STANDARD_SET_STATUSES,
    Standard,
    StandardApplicability,
    StandardSet,
    StandardSetMember,
    StandardVersion,
)
from app.services.permission import check_project_access, check_project_writable


def _require_admin(user) -> None:
    if getattr(user, "role", "") != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可维护标准主数据")


def _standard_by_code(db: Session, code: str) -> Optional[Standard]:
    return db.execute(select(Standard).where(Standard.code == code)).scalar_one_or_none()


# ------------------------------------------------------------------ 标准主数据
def list_standards(
    db: Session,
    *,
    search: str = "",
    category: str = "",
    region_code: str = "",
    professional: str = "",
    verification_state: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict:
    query = select(Standard)
    if search:
        like = f"%{search}%"
        query = query.where(Standard.code.like(like) | Standard.name.like(like))
    if category:
        query = query.where(Standard.category == category)
    if region_code:
        query = query.where(Standard.region_code == region_code)
    if professional:
        query = query.where(Standard.professional == professional)
    if verification_state:
        query = query.where(Standard.verification_state == verification_state)
    if status:
        query = query.where(Standard.status == status)
    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    rows = (
        db.execute(
            query.order_by(Standard.code).offset((page - 1) * page_size).limit(page_size)
        )
        .scalars()
        .all()
    )
    return {"items": rows, "total": total, "page": page, "page_size": page_size}


def get_standard(db: Session, standard_id: str) -> Standard:
    standard = db.get(Standard, standard_id)
    if not standard:
        err(404, "STANDARD_NOT_FOUND", "标准不存在")
    return standard


def create_standard(db: Session, user, request, payload: dict) -> Standard:
    _require_admin(user)
    if _standard_by_code(db, payload["code"]):
        err(409, "STANDARD_EXISTS", "标准编号已存在")
    standard = Standard(
        **payload,
        created_by=user.id,
    )
    db.add(standard)
    db.flush()
    record_audit(db, request, "standard.create", "standard", standard.id, None,
                 {"code": standard.code})
    db.commit()
    db.refresh(standard)
    return standard


def update_standard(db: Session, user, request, standard_id: str, payload: dict) -> Standard:
    _require_admin(user)
    standard = get_standard(db, standard_id)
    changed = {}
    for key, value in payload.items():
        if value is None:
            continue
        setattr(standard, key, value)
        changed[key] = str(value)
    record_audit(db, request, "standard.update", "standard", standard.id, None, changed)
    db.commit()
    db.refresh(standard)
    return standard


def list_versions(db: Session, standard_id: str) -> list[StandardVersion]:
    get_standard(db, standard_id)
    return list(
        db.execute(
            select(StandardVersion)
            .where(StandardVersion.standard_id == standard_id)
            .order_by(StandardVersion.created_at.desc())
        )
        .scalars()
        .all()
    )


def add_version(db: Session, user, request, standard_id: str, payload: dict) -> StandardVersion:
    _require_admin(user)
    standard = get_standard(db, standard_id)
    exists = db.execute(
        select(StandardVersion).where(
            StandardVersion.standard_id == standard_id,
            StandardVersion.version_label == payload["version_label"],
        )
    ).scalar_one_or_none()
    if exists:
        err(409, "STANDARD_VERSION_EXISTS", "该标准版本已存在")
    version = StandardVersion(
        standard_id=standard_id,
        version_label=payload["version_label"],
        effective_date=payload.get("effective_date"),
        expiry_date=payload.get("expiry_date"),
        notes=payload.get("notes", ""),
        content_hash=payload.get("content_hash", ""),
        status="draft",
    )
    db.add(version)
    db.flush()
    record_audit(db, request, "standard.version.add", "standard", standard.id, None,
                 {"version_label": version.version_label})
    db.commit()
    db.refresh(version)
    return version


def publish_version(db: Session, user, request, standard_id: str,
                    version_id: str) -> StandardVersion:
    _require_admin(user)
    standard = get_standard(db, standard_id)
    version = db.get(StandardVersion, version_id)
    if not version or version.standard_id != standard_id:
        err(404, "STANDARD_VERSION_NOT_FOUND", "标准版本不存在")
    if version.status == "published":
        return version
    # 同一标准只允许一个 published 版本
    active = db.execute(
        select(StandardVersion).where(
            StandardVersion.standard_id == standard_id,
            StandardVersion.status == "published",
        )
    ).scalars().all()
    for row in active:
        row.status = "superseded"
    version.status = "published"
    version.published_at = utcnow()
    version.published_by = user.id
    if version.effective_date and not standard.effective_date:
        standard.effective_date = version.effective_date
    standard.status = "active"
    record_audit(db, request, "standard.version.publish", "standard", standard.id, None,
                 {"version_label": version.version_label})
    db.commit()
    db.refresh(version)
    return version


def list_applicability(db: Session, standard_id: str) -> list[StandardApplicability]:
    get_standard(db, standard_id)
    return list(
        db.execute(
            select(StandardApplicability).where(
                StandardApplicability.standard_id == standard_id
            )
        )
        .scalars()
        .all()
    )


def add_applicability(db: Session, user, request, standard_id: str,
                      payload: dict) -> StandardApplicability:
    _require_admin(user)
    standard = get_standard(db, standard_id)
    exists = db.execute(
        select(StandardApplicability).where(
            StandardApplicability.standard_id == standard_id,
            StandardApplicability.engineering_type == payload.get("engineering_type", ""),
            StandardApplicability.professional == payload.get("professional", ""),
        )
    ).scalar_one_or_none()
    if exists:
        err(409, "APPLICABILITY_EXISTS", "该适用范围已存在")
    row = StandardApplicability(
        standard_id=standard_id,
        engineering_type=payload.get("engineering_type", ""),
        professional=payload.get("professional", ""),
        mandatory=payload.get("mandatory", True),
        note=payload.get("note", ""),
    )
    db.add(row)
    db.flush()
    record_audit(db, request, "standard.applicability.add", "standard", standard.id, None,
                 payload)
    db.commit()
    db.refresh(row)
    return row


# ------------------------------------------------------------------ 标准包
def _members(db: Session, set_id: str) -> list[StandardSetMember]:
    return list(
        db.execute(
            select(StandardSetMember)
            .where(StandardSetMember.set_id == set_id)
            .order_by(StandardSetMember.sort_order, StandardSetMember.standard_code)
        )
        .scalars()
        .all()
    )


def list_sets(db: Session, *, region_code: str = "", professional: str = "",
              status: str = "", search: str = "") -> list[dict]:
    query = select(StandardSet)
    if region_code:
        query = query.where(StandardSet.region_code == region_code)
    if professional:
        query = query.where(StandardSet.professional == professional)
    if status:
        query = query.where(StandardSet.status == status)
    if search:
        like = f"%{search}%"
        query = query.where(StandardSet.code.like(like) | StandardSet.name.like(like))
    rows = db.execute(query.order_by(StandardSet.code, StandardSet.version.desc())).scalars().all()
    counts = dict(
        db.execute(
            select(StandardSetMember.set_id, func.count()).group_by(StandardSetMember.set_id)
        ).all()
    )
    return [
        {
            "id": row.id,
            "code": row.code,
            "name": row.name,
            "version": row.version,
            "region_code": row.region_code,
            "professional": row.professional,
            "engineering_type": row.engineering_type,
            "status": row.status,
            "member_count": int(counts.get(row.id, 0)),
        }
        for row in rows
    ]


def get_set(db: Session, set_id: str) -> tuple[StandardSet, list[StandardSetMember]]:
    row = db.get(StandardSet, set_id)
    if not row:
        err(404, "STANDARD_SET_NOT_FOUND", "标准包不存在")
    return row, _members(db, set_id)


def create_set(db: Session, user, request, payload: dict) -> StandardSet:
    _require_admin(user)
    if not payload.get("members"):
        err(422, "STANDARD_SET_EMPTY", "标准包至少需要一个标准")
    latest = db.execute(
        select(func.max(StandardSet.version)).where(StandardSet.code == payload["code"])
    ).scalar()
    version = int(latest or 0) + 1
    row = StandardSet(
        code=payload["code"],
        name=payload["name"],
        version=version,
        region_code=payload.get("region_code", ""),
        professional=payload.get("professional", ""),
        engineering_type=payload.get("engineering_type", ""),
        description=payload.get("description", ""),
        status="draft",
        created_by=user.id,
    )
    db.add(row)
    db.flush()
    for item in payload["members"]:
        standard = item.get("standard_id") and db.get(Standard, item["standard_id"])
        if item.get("standard_id") and not standard:
            err(404, "STANDARD_NOT_FOUND", "标准包引用的标准不存在")
        if not standard:
            standard = _standard_by_code(db, item["standard_code"])
        db.add(
            StandardSetMember(
                set_id=row.id,
                standard_id=standard.id if standard else None,
                standard_code=item["standard_code"],
                standard_name=item.get("standard_name") or (standard.name if standard else ""),
                mandatory=item.get("mandatory", True),
                sort_order=item.get("sort_order", 0),
                note=item.get("note", ""),
            )
        )
    record_audit(db, request, "standard_set.create", "standard_set", row.id, None,
                 {"code": row.code, "version": version})
    db.commit()
    db.refresh(row)
    return row


def publish_set(db: Session, user, request, set_id: str) -> StandardSet:
    _require_admin(user)
    row, members = get_set(db, set_id)
    if row.status == "published":
        return row
    if not members:
        err(422, "STANDARD_SET_EMPTY", "标准包至少需要一个标准")
    previous = db.execute(
        select(StandardSet).where(
            StandardSet.code == row.code,
            StandardSet.status == "published",
            StandardSet.id != row.id,
        )
    ).scalars().all()
    for old in previous:
        old.status = "archived"
    row.status = "published"
    row.published_at = utcnow()
    record_audit(db, request, "standard_set.publish", "standard_set", row.id, None,
                 {"code": row.code, "version": row.version})
    db.commit()
    db.refresh(row)
    return row


def resolve_set_for_project(db: Session, project: Project) -> Optional[StandardSet]:
    """为工程解析可用标准包：显式绑定优先，否则按地区+专业自动匹配已发布版本。"""
    if project.standard_set_id:
        bound = db.get(StandardSet, project.standard_set_id)
        if bound and bound.status in ("published", "draft"):
            return bound
    if not project.region_code:
        return None
    query = select(StandardSet).where(
        StandardSet.status == "published",
        StandardSet.region_code == project.region_code,
    )
    if project.professional_category:
        query = query.where(StandardSet.professional == project.professional_category)
    return db.execute(query.order_by(StandardSet.version.desc())).scalars().first()


def bind_project(db: Session, user, request, project_id: str, payload: dict) -> Project:
    project = check_project_access(db, user, project_id, "editor")
    check_project_writable(project, user)
    changed = {}
    if "standard_set_id" in payload and payload["standard_set_id"] is not None:
        target = db.get(StandardSet, payload["standard_set_id"])
        if not target:
            err(404, "STANDARD_SET_NOT_FOUND", "标准包不存在")
        if target.status != "published":
            err(422, "STANDARD_SET_NOT_PUBLISHED", "只能绑定已发布的标准包")
        project.standard_set_id = target.id
        changed["standard_set_id"] = target.id
    for key in ("region_code", "professional_category"):
        if payload.get(key) is not None:
            setattr(project, key, payload[key])
            changed[key] = payload[key]
    if not changed:
        err(422, "NOTHING_TO_UPDATE", "没有可更新的字段")
    record_audit(db, request, "project.standard.bind", "project", project.id, project.id,
                 changed)
    db.commit()
    db.refresh(project)
    return project
