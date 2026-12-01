from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.schemas.auth import LoginIn, RefreshIn, RegisterIn, TokenOut, UserOut
from app.schemas.common import MessageOut
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post("/register", response_model=UserOut, status_code=201, summary="用户注册")
def register(payload: RegisterIn, request: Request, db: Session = Depends(get_db),
             bootstrap_token: str | None = Header(default=None, alias="X-Bootstrap-Token")):
    return auth_service.register(db, payload, request, bootstrap_token)


@router.post("/login", response_model=TokenOut, summary="登录获取令牌")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = auth_service.authenticate(db, payload, request)
    return auth_service.issue_tokens(db, user)


@router.post("/refresh", response_model=TokenOut, summary="刷新令牌（轮换）")
def refresh(payload: RefreshIn, db: Session = Depends(get_db)):
    return auth_service.refresh_tokens(db, payload.refresh_token)


@router.post("/logout", response_model=MessageOut, summary="退出并撤销刷新令牌")
def logout(request: Request, db: Session = Depends(get_db),
           user=Depends(get_current_user)):
    auth_service.logout(db, user)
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
    from app.models.user import User
    limit = max(1, min(limit, 50))
    q = select(User).where(User.is_active.is_(True))
    if search:
        term = f"%{search}%"
        q = q.where(or_(User.username.like(term), User.full_name.like(term),
                        User.email.like(term)))
    rows = db.execute(q.order_by(User.username).limit(limit)).scalars().all()
    return [{"id": u.id, "username": u.username, "full_name": u.full_name,
             "role": u.role} for u in rows]
