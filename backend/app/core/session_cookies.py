"""v1.5.2 浏览器会话 Cookie 与 CSRF 防护。

设计目标：
- 登录后同时下发 HttpOnly access/refresh Cookie，浏览器前端不需要把令牌写入
  localStorage；Bearer 头继续支持，API 客户端与既有集成完全兼容。
- 使用 Cookie 认证的写请求必须携带双提交 CSRF 令牌（Cookie 可读 + 请求头），
  并校验 Origin/Referer，避免跨站请求伪造。
- refresh Cookie 限定在认证路径，access Cookie 限定站点根路径。
"""
from __future__ import annotations

import hmac
import secrets
from urllib.parse import urlsplit

from fastapi import Request, Response

from app.core.config import settings
from app.core.errors import err

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def cookie_secure() -> bool:
    return bool(settings.AUTH_COOKIE_SECURE or settings.ENVIRONMENT == "production")


def _cookie_kwargs(path: str, *, http_only: bool) -> dict:
    kwargs = {
        "path": path,
        "httponly": http_only,
        "secure": cookie_secure(),
        "samesite": settings.AUTH_COOKIE_SAMESITE.lower(),
    }
    if settings.AUTH_COOKIE_DOMAIN:
        kwargs["domain"] = settings.AUTH_COOKIE_DOMAIN
    return kwargs


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_auth_cookies(response: Response, access_token: str, refresh_token: str,
                     csrf_token: str | None = None) -> str:
    csrf = csrf_token or new_csrf_token()
    response.set_cookie(
        settings.AUTH_ACCESS_COOKIE, access_token, max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        **_cookie_kwargs("/", http_only=True))
    response.set_cookie(
        settings.AUTH_REFRESH_COOKIE, refresh_token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        **_cookie_kwargs(f"{settings.API_PREFIX}/auth", http_only=True))
    # CSRF Cookie 必须可被同源 JS 读取，用于写请求的双提交校验。
    response.set_cookie(
        settings.AUTH_CSRF_COOKIE, csrf,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        **_cookie_kwargs("/", http_only=False))
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return csrf


def clear_auth_cookies(response: Response) -> None:
    for name, path, http_only in (
        (settings.AUTH_ACCESS_COOKIE, "/", True),
        (settings.AUTH_REFRESH_COOKIE, f"{settings.API_PREFIX}/auth", True),
        (settings.AUTH_CSRF_COOKIE, "/", False),
    ):
        response.delete_cookie(name, **_cookie_kwargs(path, http_only=http_only))
    response.headers["Cache-Control"] = "no-store"


def _origin_allowed(origin: str, request: Request) -> bool:
    parsed = urlsplit(origin)
    if not parsed.scheme or not parsed.netloc:
        return False
    allowed = [item.strip().rstrip("/") for item in settings.CORS_ORIGINS.split(",")
               if item.strip()]
    if "*" in allowed:
        return True
    normalized = f"{parsed.scheme}://{parsed.netloc}"
    if normalized in allowed:
        return True
    # 同源/同站：反向代理可能改写 Host（丢失端口）或终止 TLS，
    # 因此按 hostname 比较；CSRF 双提交令牌仍是主防护。
    return parsed.hostname == request.url.hostname


def verify_origin(request: Request) -> None:
    origin = request.headers.get("origin") or request.headers.get("referer") or ""
    if origin and not _origin_allowed(origin, request):
        err(403, "CSRF_ORIGIN_REJECTED", "请求来源不被信任")


def verify_csrf(request: Request) -> None:
    """校验双提交 CSRF 令牌与 Origin/Referer；失败返回 403。"""
    cookie = request.cookies.get(settings.AUTH_CSRF_COOKIE) or ""
    header = request.headers.get(settings.AUTH_CSRF_HEADER) or ""
    if not cookie or not header or not hmac.compare_digest(cookie, header):
        err(403, "CSRF_TOKEN_INVALID", "CSRF 校验失败，请刷新页面后重试")
    verify_origin(request)
