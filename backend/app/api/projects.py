from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.database import get_db
from app.core.deps import get_current_user, get_pagination
from app.core.errors import err
from app.models.document import Document
from app.models.organization import OrganizationMember
from app.models.project import Project, ProjectMember
from app.models.user import Organization, User
from app.schemas.common import MessageOut, Page
from app.schemas.project import (
    MemberIn, MemberOut, MemberUpdate, ProjectCreate, ProjectOut, ProjectUpdate,
)
from app.services.permission import (
    check_project_access, check_project_writable, get_project_or_404,
    membership_role,
)
from app.services import organization_service

router = APIRouter(prefix="/projects", tags=["工程项目"])


def _project_out(p: Project) -> ProjectOut:
    return ProjectOut.model_validate(p)


@router.get("", response_model=Page[ProjectOut], summary="项目列表（自动隔离）")
def list_projects(
    search: Optional[str] = None,
    status: Optional[str] = None,
    page: int = 1, page_size: int = 20,
    db: Session = Depends(get_db), user=Depends(get_current_user),
    paging=Depends(get_pagination),
):
    q = select(Project)
    if user.role != "system_admin":
        ids = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
        q = q.where(Project.id.in_(ids))
        # 列表必须复用详情接口的组织隔离：被移出组织后，即使残留项目成员记录，
        # 也不再返回组织工程的任何元数据。
        org_ids = select(OrganizationMember.organization_id).join(
            Organization, Organization.id == OrganizationMember.organization_id,
        ).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.status == "active",
            Organization.status == "active",
        )
        q = q.where(or_(Project.organization_id.is_(None),
                        Project.organization_id.in_(org_ids)))
    if search:
        q = q.where(or_(Project.name.like(f"%{search}%"), Project.code.like(f"%{search}%")))
    if status:
        q = q.where(Project.status == status)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.order_by(Project.created_at.desc()).offset((page-1)*page_size).limit(page_size)).scalars().all()
    return Page(items=[_project_out(p) for p in rows], total=total, page=page,
                page_size=page_size, pages=(total + page_size - 1)//page_size)


@router.post("", response_model=ProjectOut, status_code=201, summary="创建工程项目")
def create_project(payload: ProjectCreate, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    if db.execute(select(Project).where(Project.code == payload.code)).scalar_one_or_none():
        err(409, "PROJECT_CODE_EXISTS", "工程编号已存在")
    data = payload.model_dump()
    organization_id = data.get("organization_id")
    from app.services.billing_service import check_feature
    # 套餐校验可能写入/提交默认套餐，必须在配额临界区之外完成。
    check_feature(db, user, "max_projects", organization_id=organization_id)
    if organization_id:
        organization_service.check_org_access(db, user, organization_id, "admin")
        # SQLite 下只读快照会阻止后续升级为写锁：结束只读事务，让配额锁成为
        # 本事务第一个写入语句，并一直持有到工程 INSERT 提交。
        db.rollback()
        organization_service.check_quota(db, organization_id, "projects")
    basic = dict(data.pop("basic_info", {}) or {})
    basic.setdefault("name", payload.name)
    basic.setdefault("code", payload.code)
    p = Project(**data, basic_info=basic, owner_id=user.id)
    db.add(p)
    db.flush()
    db.add(ProjectMember(project_id=p.id, user_id=user.id, role="owner", added_by=user.id))
    if organization_id:
        organization_service.record_usage(db, "project.create", 1, organization_id, p.id)
    record_audit(db, request, "project.create", "project", p.id, p.id,
                 {"name": p.name, "code": p.code, "organization_id": organization_id})
    db.commit()
    db.refresh(p)
    return _project_out(p)


@router.get("/{project_id}", response_model=ProjectOut, summary="项目详情")
def get_project(project_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    return _project_out(check_project_access(db, user, project_id))


@router.patch("/{project_id}", response_model=ProjectOut, summary="修改项目基本信息（可追溯）")
def update_project(project_id: str, payload: ProjectUpdate, request: Request,
                   db: Session = Depends(get_db), user=Depends(get_current_user)):
    p = check_project_access(db, user, project_id, "editor")
    check_project_writable(p, user)
    changes = payload.model_dump(exclude_unset=True, exclude={"change_reason"})
    changed_keys = list(changes.keys())
    for key, value in changes.items():
        setattr(p, key, value)
    if "basic_info" in changes and isinstance(changes["basic_info"], dict):
        p.basic_info = changes["basic_info"]
    db.add(p)
    record_audit(db, request, "project.update", "project", p.id, p.id,
                 {"changed_fields": changed_keys, "reason": payload.change_reason or ""})
    db.commit()
    db.refresh(p)
    return _project_out(p)


@router.post("/{project_id}/archive", response_model=ProjectOut, summary="归档项目（只读）")
def archive_project(project_id: str, request: Request, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    from app.core.base import utcnow
    from app.services.permission import check_project_writable
    p = check_project_access(db, user, project_id, "owner")
    check_project_writable(p, user)
    p.status = "archived"
    p.archived_at = utcnow()
    p.archived_by = user.id
    db.add(p)
    record_audit(db, request, "project.archive", "project", p.id, p.id)
    db.commit()
    db.refresh(p)
    return _project_out(p)


@router.post("/{project_id}/unarchive", response_model=ProjectOut, summary="解除归档（仅管理员）")
def unarchive_project(project_id: str, request: Request, db: Session = Depends(get_db),
                      user=Depends(get_current_user)):
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可解除归档")
    p = get_project_or_404(db, project_id)
    p.status, p.archived_at, p.archived_by = "active", None, None
    db.add(p)
    record_audit(db, request, "project.unarchive", "project", p.id, p.id)
    db.commit()
    db.refresh(p)
    return _project_out(p)


@router.delete("/{project_id}", response_model=MessageOut, summary="删除项目（含关联检查）")
def delete_project(project_id: str, request: Request, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    p = check_project_access(db, user, project_id, "owner")
    count = db.execute(select(func.count(Document.id)).where(Document.project_id == p.id)).scalar_one()
    if count > 0:
        err(409, "PROJECT_HAS_DOCUMENTS", f"项目下仍有 {count} 份资料，请先处理后再删除")
    record_audit(db, request, "project.delete", "project", p.id, p.id,
                 {"name": p.name, "code": p.code})
    db.delete(p)
    db.commit()
    return MessageOut(message="项目已删除")


@router.get("/{project_id}/members", response_model=list[MemberOut], summary="项目成员列表")
def list_members(project_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    check_project_access(db, user, project_id)
    rows = db.execute(
        select(ProjectMember, User.username, User.full_name, User.email)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project_id)
    ).all()
    return [MemberOut(id=m.id, project_id=m.project_id, user_id=m.user_id, role=m.role,
                      permissions=m.permissions or {}, username=u, full_name=f, email=e)
            for m, u, f, e in rows]


@router.post("/{project_id}/members", response_model=MemberOut, status_code=201, summary="添加项目成员")
def add_member(project_id: str, payload: MemberIn, request: Request,
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = check_project_access(db, user, project_id, "owner")
    check_project_writable(project, user)
    target = db.get(User, payload.user_id)
    if not target:
        err(404, "USER_NOT_FOUND", "用户不存在")
    if db.execute(select(ProjectMember).where(ProjectMember.project_id == project_id,
                                              ProjectMember.user_id == payload.user_id)).scalar_one_or_none():
        err(409, "MEMBER_EXISTS", "用户已是项目成员")
    from app.services.billing_service import check_feature
    check_feature(db, user, "max_members", project_id=project_id)
    m = ProjectMember(project_id=project_id, user_id=payload.user_id,
                      role=payload.role, added_by=user.id)
    db.add(m)
    record_audit(db, request, "project.member_add", "project_member", m.id, project_id,
                 {"user_id": payload.user_id, "role": payload.role})
    db.commit()
    db.refresh(m)
    return MemberOut(id=m.id, project_id=m.project_id, user_id=m.user_id, role=m.role,
                     permissions=m.permissions or {}, username=target.username,
                     full_name=target.full_name, email=target.email)


@router.patch("/{project_id}/members/{member_id}", response_model=MemberOut, summary="修改成员角色")
def update_member(project_id: str, member_id: str, payload: MemberUpdate, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = check_project_access(db, user, project_id, "owner")
    check_project_writable(project, user)
    m = db.get(ProjectMember, member_id)
    if not m or m.project_id != project_id:
        err(404, "MEMBER_NOT_FOUND", "成员不存在")
    if m.role == "owner" and payload.role != "owner":
        owners = db.execute(select(func.count(ProjectMember.id)).where(
            ProjectMember.project_id == project_id, ProjectMember.role == "owner")).scalar_one()
        if owners <= 1:
            err(409, "LAST_OWNER", "项目必须至少保留一名负责人")
    m.role = payload.role
    if payload.permissions is not None:
        m.permissions = payload.permissions
    db.add(m)
    record_audit(db, request, "project.member_role", "project_member", m.id, project_id,
                 {"role": payload.role})
    db.commit()
    target = db.get(User, m.user_id)
    return MemberOut(id=m.id, project_id=m.project_id, user_id=m.user_id, role=m.role,
                     permissions=m.permissions or {}, username=target.username,
                     full_name=target.full_name, email=target.email)


@router.delete("/{project_id}/members/{member_id}", response_model=MessageOut, summary="移除项目成员")
def delete_member(project_id: str, member_id: str, request: Request,
                  db: Session = Depends(get_db), user=Depends(get_current_user)):
    project = check_project_access(db, user, project_id, "owner")
    check_project_writable(project, user)
    m = db.get(ProjectMember, member_id)
    if not m or m.project_id != project_id:
        err(404, "MEMBER_NOT_FOUND", "成员不存在")
    if m.role == "owner":
        owners = db.execute(select(func.count(ProjectMember.id)).where(
            ProjectMember.project_id == project_id, ProjectMember.role == "owner")).scalar_one()
        if owners <= 1:
            err(409, "LAST_OWNER", "项目必须至少保留一名负责人")
    record_audit(db, request, "project.member_remove", "project_member", m.id, project_id,
                 {"user_id": m.user_id})
    db.delete(m)
    db.commit()
    return MessageOut(message="成员已移除")
