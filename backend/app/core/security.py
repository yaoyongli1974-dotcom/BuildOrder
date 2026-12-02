from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
from jwt import PyJWTError as JWTError
import jwt

from app.core.config import settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


def _create_token(subject: str, token_type: Literal["access", "refresh"], expires: timedelta, extra: dict | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "type": token_type,
        "iat": int(now.timestamp()),
        "exp": int((now + expires).timestamp()),
        "jti": str(__import__("uuid").uuid4()),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_access_token(subject: str, session_id: str | None = None) -> str:
    # sid 绑定服务端 refresh_tokens 会话行：登出/撤销后访问令牌立即失效，
    # 而不是继续有效到 exp。兼容未携带 sid 的旧令牌（自然过期淘汰）。
    extra = {"sid": session_id} if session_id else None
    return _create_token(subject, "access",
                         timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES), extra)


def create_refresh_token(subject: str) -> tuple[str, int]:
    """返回 (token, jti)。jti 用于服务端撤销。"""
    ttl = timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    jti = str(__import__("uuid").uuid4())
    token = _create_token(subject, "refresh", ttl, {"jti": jti})
    return token, jti


def decode_token(token: str, expected_type: Literal["access", "refresh"] | None = None) -> dict:
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    if expected_type and payload.get("type") != expected_type:
        raise JWTError("token type mismatch")
    return payload
