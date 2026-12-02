"""企业组织、成员、工程权限与配额基础能力。"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import err
from app.models.attachment import Attachment
from app.models.document import Document
from app.models.organization import (
    MEMBER_STATES, ORG_ROLES, OrganizationMember, QuotaPolicy, UsageMetric,
)
from app.models.project import Project
from app.models.user import Organization, User

ORG_RANK = {"viewer": 1, "member": 2, "admin": 3, "owner": 4}


def org_role(db: Session, user, organization_id: str) -> str | None:
    if user.role == "system_admin":
        return "system_admin"
    row = db.execute(select(OrganizationMember).join(
        Organization, Organization.id == OrganizationMember.organization_id,
    ).where(
        OrganizationMember.organization_id == organization_id,
        OrganizationMember.user_id == user.id,
        OrganizationMember.status == "active",
        Organization.status == "active",
    )).scalar_one_or_none()
    return row.role if row else None


def check_org_access(db: Session, user, organization_id: str, min_role: str = "viewer") -> Organization:
    org = db.get(Organization, organization_id)
    if not org or org.status == "disabled":
        err(404, "ORGANIZATION_NOT_FOUND", "组织不存在")
    role = org_role(db, user, organization_id)
    if role is None:
        err(403, "ORGANIZATION_FORBIDDEN", "非组织成员无权访问")
    if role != "system_admin" and ORG_RANK.get(role, 0) < ORG_RANK.get(min_role, 99):
        err(403, "ORGANIZATION_ROLE_REQUIRED", "组织角色权限不足")
    return org


def create_organization(db: Session, user, name: str, code: str, plan: str = "standard") -> Organization:
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可创建企业组织")
    if db.execute(select(Organization).where(Organization.code == code)).scalar_one_or_none():
        err(409, "ORGANIZATION_CODE_EXISTS", "组织编码已存在")
    org = Organization(name=name, code=code, plan=plan, status="active",
                       license_status="active", created_by=user.id)
    db.add(org)
    db.flush()
    db.add(OrganizationMember(organization_id=org.id, user_id=user.id, role="owner",
                              status="active", joined_at=utcnow(), invited_by=user.id))
    db.commit()
    db.refresh(org)
    return org


def list_organizations(db: Session, user) -> list[dict]:
    if user.role == "system_admin":
        orgs = db.execute(select(Organization).order_by(Organization.created_at.desc())).scalars().all()
    else:
        ids = select(OrganizationMember.organization_id).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.status == "active")
        orgs = db.execute(select(Organization).where(
            Organization.id.in_(ids)).order_by(Organization.created_at.desc())).scalars().all()
    result = []
    for org in orgs:
        role = org_role(db, user, org.id)
        result.append({
            "id": org.id, "name": org.name, "code": org.code, "status": org.status,
            "plan": org.plan, "license_status": org.license_status,
            "role": role, "created_at": org.created_at,
        })
    return result


def add_member(db: Session, admin, organization_id: str, user_id: str, role: str = "member",
               direct: bool = True) -> tuple[OrganizationMember, str | None]:
    check_org_access(db, admin, organization_id, "admin")
    if role not in ORG_ROLES:
        err(422, "INVALID_ORG_ROLE", "组织角色无效")
    target = db.get(User, user_id)
    if not target or not target.is_active:
        err(404, "USER_NOT_FOUND", "用户不存在或已停用")
    # 锁组织行，串行化成员配额检查与成员写入，避免并发超额。
    lock_organization(db, organization_id)
    check_quota(db, organization_id, "users")
    existing = db.execute(select(OrganizationMember).where(
        OrganizationMember.organization_id == organization_id,
        OrganizationMember.user_id == user_id)).scalar_one_or_none()
    caller_role = org_role(db, admin, organization_id)
    if role == "owner" and caller_role not in {"owner", "system_admin"}:
        err(403, "ORG_OWNER_REQUIRED", "仅组织所有者可授予所有者角色")
    if existing:
        if existing.status == "removed":
            existing.status = "active"
            existing.role = role
            existing.joined_at = utcnow()
            # 复活成员必须清除旧邀请凭据，避免历史令牌重新生效。
            existing.invitation_token_hash = ""
            existing.invitation_expires_at = None
            db.add(existing)
            db.commit()
            return existing, None
        err(409, "ORGANIZATION_MEMBER_EXISTS", "用户已是组织成员")
    token = secrets.token_urlsafe(32)
    member = OrganizationMember(
        organization_id=organization_id, user_id=user_id, role=role,
        status="active" if direct else "invited", invited_by=admin.id,
        joined_at=utcnow() if direct else None,
        invitation_token_hash=hashlib.sha256(token.encode()).hexdigest() if not direct else "",
        invitation_expires_at=utcnow() + timedelta(days=7) if not direct else None,
    )
    db.add(member)
    db.commit()
    db.refresh(member)
    return member, (None if direct else token)


def accept_invitation(db: Session, user, token: str) -> OrganizationMember:
    digest = hashlib.sha256(token.encode()).hexdigest()
    member = db.execute(select(OrganizationMember).where(
        OrganizationMember.invitation_token_hash == digest)
        .with_for_update()).scalar_one_or_none()
    # 撤销/暂停/移除后必须立即失效：只有仍处于 invited 的成员才能接受邀请。
    if (not member or member.status != "invited"
            or not member.invitation_expires_at
            or member.invitation_expires_at < utcnow()):
        err(404, "INVITATION_INVALID", "邀请不存在或已过期")
    if member.user_id != user.id:
        err(403, "INVITATION_FORBIDDEN", "该邀请不属于当前用户")
    # 条件 UPDATE 让“并发接受同一邀请”只有一个事务成功；不能只依赖读后写。
    now = utcnow()
    result = db.execute(update(OrganizationMember).where(
        OrganizationMember.id == member.id,
        OrganizationMember.status == "invited",
        OrganizationMember.invitation_token_hash == digest,
    ).values(status="active", joined_at=now, invitation_token_hash="",
             invitation_expires_at=None))
    if result.rowcount != 1:
        db.rollback()
        err(409, "INVITATION_ALREADY_ACCEPTED", "邀请已被接受或已失效")
    db.commit()
    db.expire(member)
    db.refresh(member)
    return member


def list_members(db: Session, user, organization_id: str) -> list[dict]:
    check_org_access(db, user, organization_id)
    rows = db.execute(select(OrganizationMember, User).join(
        User, User.id == OrganizationMember.user_id).where(
        OrganizationMember.organization_id == organization_id)
        .order_by(OrganizationMember.created_at)).all()
    return [{
        "id": m.id, "organization_id": m.organization_id, "user_id": m.user_id,
        "username": u.username, "full_name": u.full_name, "email": u.email,
        "role": m.role, "status": m.status, "joined_at": m.joined_at,
    } for m, u in rows]


def update_member(db: Session, admin, organization_id: str, member_id: str,
                  role: str, status: str) -> OrganizationMember:
    check_org_access(db, admin, organization_id, "admin")
    if role not in ORG_ROLES or status not in MEMBER_STATES:
        err(422, "INVALID_MEMBER_UPDATE", "角色或状态无效")
    # 锁组织行，使“最后一名 owner”校验与写入在同一临界区，避免并发降级竞态。
    lock_organization(db, organization_id)
    member = db.get(OrganizationMember, member_id)
    if not member or member.organization_id != organization_id:
        err(404, "ORGANIZATION_MEMBER_NOT_FOUND", "组织成员不存在")
    caller_role = org_role(db, admin, organization_id)
    if caller_role != "system_admin":
        caller_rank = ORG_RANK.get(caller_role or "", 0)
        # 不允许越级授予/修改：admin 不能把自己或他人提升为 owner，也不能
        # 修改/降级 owner。
        if caller_rank < ORG_RANK.get(member.role, 99):
            err(403, "ORG_ROLE_ESCALATION", "不能修改高于自身角色的组织成员")
        if caller_rank < ORG_RANK.get(role, 99):
            err(403, "ORG_ROLE_ESCALATION", "不能授予高于自身角色的组织角色")
    if member.role == "owner" and (role != "owner" or status != "active"):
        owners = db.execute(select(func.count(OrganizationMember.id)).where(
            OrganizationMember.organization_id == organization_id,
            OrganizationMember.role == "owner",
            OrganizationMember.status == "active")).scalar_one()
        if owners <= 1:
            err(409, "LAST_ORGANIZATION_OWNER", "组织必须至少保留一名所有者")
    member.role, member.status = role, status
    if status in {"suspended", "removed"}:
        # 撤销成员时同步吊销未接受的邀请凭据。
        member.invitation_token_hash = ""
        member.invitation_expires_at = None
    db.add(member)
    db.commit()
    db.refresh(member)
    return member


# ---------- 配额与用量 ----------
def lock_organization(db: Session, organization_id: str) -> None:
    """锁定组织行，把「检查配额 + 写入资源」串行化到同一事务。

    PostgreSQL 使用 SELECT ... FOR UPDATE；SQLite 不支持行锁，改用无副作用的
    UPDATE 获取数据库写锁（必须在任何只读快照之前调用，并持有到调用方提交）。
    """
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(Organization).where(
            Organization.id == organization_id).values(updated_at=Organization.updated_at))
    else:
        db.execute(select(Organization.id).where(
            Organization.id == organization_id).with_for_update())


def get_policy(db: Session, organization_id: str) -> QuotaPolicy | None:
    return db.execute(select(QuotaPolicy).where(
        QuotaPolicy.organization_id == organization_id)).scalar_one_or_none()


def set_policy(db: Session, user, organization_id: str, data: dict) -> QuotaPolicy:
    check_org_access(db, user, organization_id, "admin")
    lock_organization(db, organization_id)
    policy = get_policy(db, organization_id)
    if not policy:
        policy = QuotaPolicy(organization_id=organization_id)
        db.add(policy)
    for key in ("max_users", "max_projects", "max_documents", "max_storage_bytes",
                "max_api_calls_per_day", "template_library", "enabled"):
        if key in data:
            setattr(policy, key, data[key])
    # 不允许把上限调到当前用量以下：否则组织立即处于超额状态，后续所有写入
    # 都无法恢复，配额也就失去意义。
    snapshot = usage_snapshot(db, organization_id)
    for key, metric in (("max_users", "users"), ("max_projects", "projects"),
                        ("max_documents", "documents"),
                        ("max_storage_bytes", "storage_bytes")):
        limit = getattr(policy, key)
        if limit is not None and snapshot.get(metric, 0) > limit:
            db.rollback()
            err(409, "QUOTA_BELOW_USAGE", "配额上限不能低于当前用量", {
                "metric": metric, "limit": limit, "current": snapshot.get(metric, 0)})
    db.commit()
    db.refresh(policy)
    return policy


def usage_snapshot(db: Session, organization_id: str) -> dict:
    users = db.execute(select(func.count(OrganizationMember.id)).where(
        OrganizationMember.organization_id == organization_id,
        OrganizationMember.status.in_(["active", "invited"]))).scalar_one()
    projects = db.execute(select(func.count(Project.id)).where(
        Project.organization_id == organization_id)).scalar_one()
    documents = db.execute(select(func.count(Document.id)).join(
        Project, Project.id == Document.project_id).where(
        Project.organization_id == organization_id)).scalar_one()
    storage = db.execute(select(func.coalesce(func.sum(Attachment.size), 0)).join(
        Project, Project.id == Attachment.project_id).where(
        Project.organization_id == organization_id)).scalar_one()
    return {"users": users, "projects": projects, "documents": documents,
            "storage_bytes": int(storage or 0)}


def check_quota(db: Session, organization_id: str | None, metric: str,
                increment: int = 1) -> None:
    if not organization_id:
        return
    # 必须在任何快照读之前加锁：COUNT → 比较 → INSERT 若不串行化会超发。
    # 锁由调用方事务持有到资源 INSERT 提交为止。
    lock_organization(db, organization_id)
    policy = get_policy(db, organization_id)
    if not policy or not policy.enabled:
        return
    limit = {
        "users": policy.max_users, "projects": policy.max_projects,
        "documents": policy.max_documents, "storage_bytes": policy.max_storage_bytes,
    }.get(metric)
    if limit is None:
        return
    current = usage_snapshot(db, organization_id)
    key = "storage_bytes" if metric == "storage_bytes" else metric
    if current.get(key, 0) + increment > limit:
        err(402, "QUOTA_EXCEEDED", "企业配额不足，请联系管理员", {
            "metric": metric, "limit": limit, "current": current.get(key, 0)})


def record_usage(db: Session, metric: str, value: int = 1,
                 organization_id: str | None = None, project_id: str | None = None,
                 detail: dict | None = None, commit: bool = False) -> UsageMetric:
    period = utcnow().strftime("%Y-%m-%d")
    row = UsageMetric(organization_id=organization_id, project_id=project_id,
                      metric=metric, value=value, period=period, detail=detail or {})
    db.add(row)
    if commit:
        db.commit()
    return row


def list_usage(db: Session, user, organization_id: str, metric: str | None = None,
               limit: int = 100) -> list[dict]:
    check_org_access(db, user, organization_id)
    q = select(UsageMetric).where(UsageMetric.organization_id == organization_id)
    if metric:
        q = q.where(UsageMetric.metric == metric)
    rows = db.execute(q.order_by(UsageMetric.created_at.desc()).limit(limit)).scalars().all()
    return [{"id": r.id, "metric": r.metric, "value": r.value, "period": r.period,
             "project_id": r.project_id, "detail": r.detail, "created_at": r.created_at}
            for r in rows]
