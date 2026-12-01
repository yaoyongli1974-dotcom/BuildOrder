from typing import Optional

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from jwt import PyJWTError as JWTError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.errors import err
from app.core.security import decode_token
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_PREFIX}/auth/login", auto_error=False
)


def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not token:
        err(401, "UNAUTHORIZED", "需要登录认证")
    try:
        payload = decode_token(token, "access")
        user_id = payload.get("sub")
    except JWTError:
        err(401, "INVALID_TOKEN", "认证令牌无效或已过期")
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
