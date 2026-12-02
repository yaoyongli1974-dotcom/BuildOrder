"""统一租户守卫：API 与异步任务复用同一身份/组织/项目/能力判定。

异步任务的入队与执行之间可能存在数秒到数小时的间隔，期间组织可能被禁用、
成员被移除、项目被归档或角色被下调。后台执行器必须在每次真正写入之前重新
解析租户上下文，而不是信任入队时缓存的身份。本模块集中实现该判定。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ApiError, err
from app.models.user import Organization, User
from app.services.permission import check_project_access, require_capability


def _load_user(db: Session, user_or_id) -> User:
    """接受 ORM 用户或用户 ID；用户不存在/已停用一律拒绝（含任务创建者）。"""
    user = db.get(User, user_or_id) if isinstance(user_or_id, str) else user_or_id
    if user is None:
        err(403, "TENANT_USER_MISSING", "任务创建用户已不存在")
    if not user.is_active:
        err(403, "TENANT_USER_INACTIVE", "任务创建用户已停用")
    return user


def resolve_tenant(db: Session, user_or_id, project_id: str, *,
                   capability: str | None = None, min_role: str = "viewer",
                   for_write: bool = False):
    """在当前数据库状态下重新解析租户上下文，返回通过校验的项目。

    - capability: 额外的能力校验（read/edit/review/export/manage），系统管理员豁免。
    - for_write: 写入型任务要求组织处于 active、项目未归档；未指定 capability 时
      默认要求 edit 能力。归档项目对系统管理员同样不可写入，避免绕过只读状态。
    """
    user = _load_user(db, user_or_id)
    project = check_project_access(db, user, project_id, min_role)

    # check_project_access 对系统管理员不检查组织状态；后台任务必须补齐这一层，
    # 否则组织被禁用后管理员身份的已排队任务仍能继续写入。
    if project.organization_id:
        org = db.get(Organization, project.organization_id)
        if org is None or org.status != "active":
            err(403, "TENANT_ORG_INACTIVE", "项目所属组织已停用或不存在")

    if capability:
        require_capability(db, user, project_id, capability)
    elif for_write:
        require_capability(db, user, project_id, "edit")

    if for_write and project.status == "archived":
        err(409, "TENANT_PROJECT_ARCHIVED", "项目已归档，后台任务拒绝写入")
    return project


def guard_job(db: Session, job, *, capability: str) -> bool:
    """异步执行器的二次守卫；拒绝时把任务落为 failed，调用方应立即结束执行。

    job 需具备 created_by / project_id / status / error / finished_at 字段，
    且必须是当前 session 加载的实例，保证失败状态与守卫检查处于同一事务。
    """
    try:
        resolve_tenant(db, job.created_by, job.project_id,
                       capability=capability, for_write=True)
        return True
    except ApiError as exc:
        job.status = "failed"
        job.error = f"TENANT_GUARD_DENIED:{exc.code}"
        job.finished_at = utcnow()
        db.add(job)
        db.commit()
        return False
