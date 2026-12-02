from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.database import get_db
from app.core.deps import get_current_user, require_system_admin
from app.core.errors import err
from app.models.organization import OrganizationMember
from app.services import organization_service

router = APIRouter(prefix="/organizations", tags=["企业与权限"])


class OrganizationIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=1, max_length=100)
    plan: str = Field(default="standard", max_length=30)


class MemberIn(BaseModel):
    user_id: str
    role: str = Field(default="member", pattern="^(owner|admin|member|viewer)$")
    direct: bool = True


class MemberPatch(BaseModel):
    role: str = Field(pattern="^(owner|admin|member|viewer)$")
    status: str = Field(default="active", pattern="^(invited|active|suspended|removed)$")


class InvitationAccept(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class QuotaIn(BaseModel):
    max_users: Optional[int] = Field(default=None, ge=0)
    max_projects: Optional[int] = Field(default=None, ge=0)
    max_documents: Optional[int] = Field(default=None, ge=0)
    max_storage_bytes: Optional[int] = Field(default=None, ge=0)
    max_api_calls_per_day: Optional[int] = Field(default=None, ge=0)
    template_library: str = Field(default="public", max_length=30)
    enabled: bool = True


@router.post("", status_code=201, summary="创建企业组织（管理员）")
def create_org(payload: OrganizationIn, request: Request, db: Session = Depends(get_db),
               admin=Depends(require_system_admin)):
    org = organization_service.create_organization(db, admin, payload.name, payload.code,
                                                  payload.plan)
    record_audit(db, request, "organization.create", "organization", org.id,
                 summary={"name": org.name, "code": org.code})
    db.commit()
    return {"id": org.id, "name": org.name, "code": org.code, "status": org.status,
            "plan": org.plan, "license_status": org.license_status}


@router.get("", summary="我所属的组织")
def list_orgs(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return organization_service.list_organizations(db, user)


@router.get("/{organization_id}/members", summary="组织成员")
def list_members(organization_id: str, db: Session = Depends(get_db),
                 user=Depends(get_current_user)):
    return organization_service.list_members(db, user, organization_id)


@router.post("/{organization_id}/members", status_code=201, summary="添加/邀请组织成员")
def add_member(organization_id: str, payload: MemberIn, request: Request,
               db: Session = Depends(get_db), user=Depends(get_current_user)):
    member, token = organization_service.add_member(
        db, user, organization_id, payload.user_id, payload.role, payload.direct)
    record_audit(db, request, "organization.member_add", "organization_member", member.id,
                 summary={"organization_id": organization_id, "user_id": payload.user_id,
                          "role": payload.role, "status": member.status})
    return {"id": member.id, "organization_id": member.organization_id,
            "user_id": member.user_id, "role": member.role, "status": member.status,
            "invitation_token": token}


@router.patch("/{organization_id}/members/{member_id}", summary="修改组织成员角色/状态")
def update_member(organization_id: str, member_id: str, payload: MemberPatch,
                  request: Request, db: Session = Depends(get_db),
                  user=Depends(get_current_user)):
    member = organization_service.update_member(
        db, user, organization_id, member_id, payload.role, payload.status)
    record_audit(db, request, "organization.member_update", "organization_member",
                 member.id, summary={"role": member.role, "status": member.status})
    return {"id": member.id, "role": member.role, "status": member.status}


@router.post("/invitations/accept", summary="接受组织邀请")
def accept_invitation(payload: InvitationAccept, request: Request,
                      db: Session = Depends(get_db), user=Depends(get_current_user)):
    member = organization_service.accept_invitation(db, user, payload.token)
    record_audit(db, request, "organization.invitation_accept", "organization_member",
                 member.id, summary={"organization_id": member.organization_id})
    return {"id": member.id, "organization_id": member.organization_id,
            "role": member.role, "status": member.status}


@router.get("/{organization_id}/quota", summary="企业配额")
def get_quota(organization_id: str, db: Session = Depends(get_db),
              user=Depends(get_current_user)):
    organization_service.check_org_access(db, user, organization_id)
    policy = organization_service.get_policy(db, organization_id)
    snapshot = organization_service.usage_snapshot(db, organization_id)
    if not policy:
        return {"organization_id": organization_id, "configured": False,
                "usage": snapshot, "policy": None}
    return {"organization_id": organization_id, "configured": True,
            "usage": snapshot, "policy": {
                "max_users": policy.max_users, "max_projects": policy.max_projects,
                "max_documents": policy.max_documents,
                "max_storage_bytes": policy.max_storage_bytes,
                "max_api_calls_per_day": policy.max_api_calls_per_day,
                "template_library": policy.template_library, "enabled": policy.enabled,
            }}


@router.put("/{organization_id}/quota", summary="配置企业配额（组织管理员）")
def set_quota(organization_id: str, payload: QuotaIn, request: Request,
              db: Session = Depends(get_db), user=Depends(get_current_user)):
    policy = organization_service.set_policy(db, user, organization_id, payload.model_dump())
    record_audit(db, request, "organization.quota_update", "organization", organization_id,
                 summary=payload.model_dump())
    return {"organization_id": organization_id, "configured": True, "policy": {
        "max_users": policy.max_users, "max_projects": policy.max_projects,
        "max_documents": policy.max_documents, "max_storage_bytes": policy.max_storage_bytes,
        "max_api_calls_per_day": policy.max_api_calls_per_day,
        "template_library": policy.template_library, "enabled": policy.enabled,
    }}


@router.get("/{organization_id}/usage", summary="企业用量明细")
def usage(organization_id: str, metric: Optional[str] = None, limit: int = 100,
          db: Session = Depends(get_db), user=Depends(get_current_user)):
    return organization_service.list_usage(db, user, organization_id, metric,
                                           max(1, min(limit, 500)))


@router.get("/{organization_id}/usage/snapshot", summary="企业用量汇总")
def usage_snapshot(organization_id: str, db: Session = Depends(get_db),
                   user=Depends(get_current_user)):
    organization_service.check_org_access(db, user, organization_id)
    return {"organization_id": organization_id,
            "usage": organization_service.usage_snapshot(db, organization_id)}
