from typing import Optional

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from jwt import PyJWTError as JWTError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.errors import err
from app.core.security import decode_token
from app.core.session_cookies import UNSAFE_METHODS, verify_csrf
from app.models.user import RefreshToken, User

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_PREFIX}/auth/login", auto_error=False
)


def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    source = "bearer"
    if not token and settings.AUTH_COOKIE_ENABLED:
        # v1.5.2：浏览器会话可直接使用 HttpOnly Cookie；不改变 Bearer 认证路径。
        token = request.cookies.get(settings.AUTH_ACCESS_COOKIE)
        source = "cookie"
    if not token:
        err(401, "UNAUTHORIZED", "需要登录认证")
    if source == "cookie" and request.method.upper() in UNSAFE_METHODS:
        verify_csrf(request)
    try:
        payload = decode_token(token, "access")
        user_id = payload.get("sub")
    except JWTError:
        err(401, "INVALID_TOKEN", "认证令牌无效或已过期")
    sid = payload.get("sid")
    if sid:
        # 访问令牌绑定登录会话：登出/刷新轮换/重放撤销后立即失效。
        session = db.get(RefreshToken, sid)
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if (session is None or session.revoked_at is not None
                or session.expires_at < now or session.user_id != user_id):
            err(401, "SESSION_REVOKED", "登录会话已失效，请重新登录")
    user = db.get(User, user_id)
    if not user or not user.is_active:
        err(401, "USER_INACTIVE", "用户不存在或已停用")
    request.state.user = user
    # 中间件不得在事务回滚后惰性加载 ORM 属性：回滚会 expire 对象，
    # 二次访问会抛 DetachedInstanceError 并导致连接被重置而非返回 500。
    request.state.user_id = user.id
    request.state.username = user.username
    return user


def require_system_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "system_admin":
        err(403, "ADMIN_REQUIRED", "仅系统管理员可执行该操作")
    return user


def get_pagination(page: int = 1, page_size: int = 20) -> tuple[int, int]:
    if page < 1 or page_size < 1 or page_size > 200:
        err(422, "INVALID_PAGINATION", "分页参数无效（page>=1, 1<=page_size<=200）")
    return page, page_size
