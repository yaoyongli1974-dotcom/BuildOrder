from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.session_cookies import (
    clear_auth_cookies, set_auth_cookies, verify_csrf, verify_origin,
)
from app.schemas.auth import LoginIn, RefreshIn, RegisterIn, TokenOut, UserOut
from app.schemas.common import MessageOut
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post("/register", response_model=UserOut, status_code=201, summary="用户注册")
def register(payload: RegisterIn, request: Request, db: Session = Depends(get_db),
             bootstrap_token: str | None = Header(default=None, alias="X-Bootstrap-Token")):
    return auth_service.register(db, payload, request, bootstrap_token)


@router.post("/login", response_model=TokenOut, summary="登录获取令牌或建立 Cookie 会话")
def login(payload: LoginIn, request: Request, response: Response,
          db: Session = Depends(get_db)):
    user = auth_service.authenticate(db, payload, request)
    tokens = auth_service.issue_tokens(db, user)
    if payload.cookie_session and settings.AUTH_COOKIE_ENABLED:
        verify_origin(request)
        set_auth_cookies(response, tokens.access_token, tokens.refresh_token)
        # 不回传任何令牌明文：XSS 即使读取登录响应也无法窃取长期凭据。
        return TokenOut(access_token="", refresh_token="", expires_in=tokens.expires_in)
    return tokens


@router.post("/refresh", response_model=TokenOut, summary="刷新令牌（轮换）")
def refresh(request: Request, response: Response,
            payload: RefreshIn | None = None, db: Session = Depends(get_db)):
    body_token = (payload.refresh_token or "") if payload else ""
    cookie_token = (request.cookies.get(settings.AUTH_REFRESH_COOKIE, "")
                    if settings.AUTH_COOKIE_ENABLED else "")
    token = body_token or cookie_token
    if not token:
        from app.core.errors import err
        err(401, "INVALID_REFRESH_TOKEN", "缺少刷新令牌")
    via_cookie = not body_token
    if via_cookie:
        # 自动携带的 Cookie 必须通过 CSRF 双提交校验；请求体令牌不受 CSRF 影响。
        verify_csrf(request)
    tokens = auth_service.refresh_tokens(db, token)
    if via_cookie:
        set_auth_cookies(response, tokens.access_token, tokens.refresh_token)
        return TokenOut(access_token="", refresh_token="", expires_in=tokens.expires_in)
    return tokens


@router.post("/logout", response_model=MessageOut, summary="退出并撤销刷新令牌")
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           user=Depends(get_current_user)):
    auth_service.logout(db, user)
    clear_auth_cookies(response)
    from app.core.audit import record_audit
    record_audit(db, request, "auth.logout", "user", user.id, commit=True)
    return MessageOut(message="已退出登录")


@router.get("/me", response_model=UserOut, summary="当前用户信息")
def me(user=Depends(get_current_user)):
    return user


@router.get("/users", summary="用户检索（审核人/成员选择）")
def list_users(search: str = "", limit: int = 20, db: Session = Depends(get_db),
               user=Depends(get_current_user)):
    from sqlalchemy import or_, select
    from app.models.organization import OrganizationMember
    from app.models.user import Organization, User
    limit = max(1, min(limit, 50))
    q = select(User).where(User.is_active.is_(True))
    if user.role != "system_admin":
        # 仅允许检索与自己同属活跃组织的用户，避免跨租户用户目录与邮箱枚举。
        my_orgs = select(OrganizationMember.organization_id).join(
            Organization, Organization.id == OrganizationMember.organization_id,
        ).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.status == "active",
            Organization.status == "active")
        shared = select(OrganizationMember.user_id).where(
            OrganizationMember.organization_id.in_(my_orgs),
            OrganizationMember.status == "active")
        q = q.where(User.id.in_(shared))
    if search:
        term = f"%{search}%"
        q = q.where(or_(User.username.like(term), User.full_name.like(term),
                        User.email.like(term)))
    rows = db.execute(q.order_by(User.username).limit(limit)).scalars().all()
    return [{"id": u.id, "username": u.username, "full_name": u.full_name,
             "role": u.role} for u in rows]
