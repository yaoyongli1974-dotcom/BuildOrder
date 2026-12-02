import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Request
from jwt import PyJWTError as JWTError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.audit import record_audit
from app.core.config import settings
from app.core.errors import err
from app.core.security import (
    create_access_token, create_refresh_token, decode_token,
    hash_password, verify_password,
)
from app.models.user import RefreshToken, User
from app.schemas.auth import LoginIn, RegisterIn, TokenOut


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def register(db: Session, data: RegisterIn, request: Request | None = None,
             bootstrap_token: str | None = None) -> User:
    exists = db.execute(
        select(User).where((User.email == data.email) | (User.username == data.username))
    ).first()
    if exists:
        err(409, "USER_EXISTS", "用户名或邮箱已被注册")
    # 首用户自动成为系统管理员，便于初始部署。
    # 生产环境必须提供 BOOTSTRAP_ADMIN_TOKEN，避免公网部署时被他人抢先注册为管理员。
    count = db.execute(select(User).limit(2)).scalars().all()
    is_first = len(count) == 0
    if is_first:
        required = settings.BOOTSTRAP_ADMIN_TOKEN
        if settings.ENVIRONMENT == "production" and not required:
            err(503, "BOOTSTRAP_DISABLED",
                "生产环境未启用首次管理员注册；请配置 BOOTSTRAP_ADMIN_TOKEN 并使用 X-Bootstrap-Token 初始化")
        if required and not bootstrap_token:
            err(403, "BOOTSTRAP_TOKEN_REQUIRED", "首次管理员注册需要提供初始化令牌")
        if required and not secrets.compare_digest(bootstrap_token or "", required):
            record_audit(db, request, "auth.bootstrap_failed", "user", data.username,
                         result="failure", summary={"username": data.username}, commit=True)
            err(403, "BOOTSTRAP_TOKEN_INVALID", "初始化令牌不正确")
    role = "system_admin" if is_first else "user"
    user = User(
        email=data.email, username=data.username, full_name=data.full_name,
        hashed_password=hash_password(data.password), role=role,
    )
    db.add(user)
    db.flush()
    record_audit(db, request, "auth.register", "user", user.id,
                 summary={"username": user.username}, commit=False)
    db.commit()
    db.refresh(user)
    return user


def authenticate(db: Session, data: LoginIn, request: Request | None = None) -> User:
    user = db.execute(select(User).where(User.username == data.username)).scalar_one_or_none()
    if not user or not verify_password(data.password, user.hashed_password):
        record_audit(db, request, "auth.login_failed", "user", data.username,
                     result="failure", summary={"username": data.username}, commit=True)
        err(401, "BAD_CREDENTIALS", "用户名或密码错误")
    if not user.is_active:
        err(403, "USER_INACTIVE", "用户已被停用")
    user.last_login_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(user)
    record_audit(db, request, "auth.login", "user", user.id,
                 summary={"username": user.username}, commit=False)
    db.commit()
    db.refresh(user)
    return user


def issue_tokens(db: Session, user: User) -> TokenOut:
    refresh, jti = create_refresh_token(user.id)
    # 访问令牌绑定会话 jti：服务端撤销刷新令牌后，访问令牌立即失效。
    access = create_access_token(user.id, session_id=jti)
    db.add(RefreshToken(
        jti=jti, user_id=user.id, token_hash=_token_hash(refresh),
        expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7),
    ))
    db.commit()
    from app.core.config import settings
    return TokenOut(
        access_token=access, refresh_token=refresh,
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


def refresh_tokens(db: Session, token: str) -> TokenOut:
    try:
        payload = decode_token(token, "refresh")
    except JWTError:
        err(401, "INVALID_REFRESH_TOKEN", "刷新令牌无效或已过期")
    jti = payload.get("jti")
    # 加行锁并在同一事务内原子撤销：两个并发刷新只能有一个成功轮换，
    # 避免同一个 refresh token 被双花（SQLite 同样靠条件 UPDATE 保证）。
    row = db.execute(select(RefreshToken).where(RefreshToken.jti == jti)
                     .with_for_update()).scalar_one_or_none()
    if not row or row.token_hash != _token_hash(token):
        err(401, "REFRESH_TOKEN_REVOKED", "刷新令牌已失效")
    if row.revoked_at:
        # 已轮换的旧令牌再次出现，视为重放：可选撤销该用户全部会话，阻止攻击者继续使用。
        if settings.REVOKE_SESSIONS_ON_REFRESH_REUSE:
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            rows = db.execute(
                select(RefreshToken).where(
                    RefreshToken.user_id == row.user_id,
                    RefreshToken.revoked_at.is_(None),
                )
            ).scalars().all()
            for item in rows:
                item.revoked_at = now
                db.add(item)
        record_audit(db, None, "auth.refresh_reuse_detected", "user", row.user_id,
                     result="failure", summary={"jti": jti}, commit=False)
        db.commit()
        err(401, "REFRESH_TOKEN_REUSE", "刷新令牌已被使用或撤销，请重新登录")
    if row.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        err(401, "REFRESH_TOKEN_EXPIRED", "刷新令牌已过期")
    user = db.get(User, payload.get("sub"))
    if not user or not user.is_active or row.user_id != user.id:
        err(401, "USER_INACTIVE", "用户不存在或已停用")
    # 轮换：条件撤销旧令牌，rowcount 必须为 1；否则说明已被其他并发请求使用。
    claimed = db.execute(
        update(RefreshToken)
        .where(RefreshToken.jti == jti, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc).replace(tzinfo=None))
    ).rowcount
    if claimed != 1:
        db.rollback()
        err(401, "REFRESH_TOKEN_REUSE", "刷新令牌已被使用或撤销，请重新登录")
    db.flush()
    return issue_tokens(db, user)


def logout(db: Session, user: User) -> None:
    """退出登录：撤销该用户全部未失效的刷新令牌（终止所有会话）。

    Bearer 头传入的是 access token，无法定位单个 refresh jti；
    主动登出按“终止全部会话”处理，避免遗留可用刷新令牌。
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = db.execute(
        select(RefreshToken).where(
            RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
        )
    ).scalars().all()
    for row in rows:
        row.revoked_at = now
        db.add(row)
    if rows:
        db.commit()
