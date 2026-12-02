import logging
import re
import time
import uuid
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.core.context import get_request_id, request_id_var
from app.core.errors import error_payload
from app.core import metrics

logger = logging.getLogger("zhuxu")
_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
_NUM_RE = re.compile(r"/\d+")


def _metric_path(request: Request) -> str:
    route = request.scope.get("route")
    if route is None:
        # 未匹配路由统一聚合，防止随机 404 路径制造无限时间序列。
        return "<unmatched>"
    path = getattr(route, "path", None) or "<unmatched>"
    path = _UUID_RE.sub(":id", path)
    return _NUM_RE.sub("/:n", path)


def trusted_proxy_client_ip(forwarded: str) -> str:
    """取代理链最右一跳（由最近的可信代理写入），忽略客户端可伪造的左侧值。"""
    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    return parts[-1] if parts else ""


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        # 请求 ID 会写入审计表与日志：限制长度和字符集，避免超长值或注入。
        rid = re.sub(r"[^A-Za-z0-9._-]", "", rid)[:128] or str(uuid.uuid4())
        # BaseHTTPMiddleware 在子任务中执行下游应用，contextvar 可能不可见；
        # 同时写入 request.state 供异常处理器回退读取。
        request.state.request_id = rid
        token = request_id_var.set(rid)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = rid
            return response
        finally:
            request_id_var.reset(token)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """基础内存限流：按客户端 IP 的每分钟请求数，生产可替换为 Redis。"""

    def __init__(self, app):
        super().__init__(app)
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._limit = settings.RATE_LIMIT_PER_MINUTE

    async def dispatch(self, request: Request, call_next):
        if (request.url.path in {"/health", "/metrics"}
                or request.url.path.startswith("/health/")
                or request.url.path in {"/docs", "/openapi.json", "/redoc"}):
            return await call_next(request)
        ip = request.client.host if request.client else "unknown"
        if settings.TRUST_PROXY_HEADERS:
            forwarded = request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip")
            if forwarded:
                ip = trusted_proxy_client_ip(forwarded) or ip
        # 有界 key 集合：避免伪造来源/海量 IP 造成内存无限增长。
        if ip not in self._hits and len(self._hits) >= 10000:
            ip = "__overflow__"
        now = time.monotonic()
        q = self._hits[ip]
        while q and q[0] <= now - 60:
            q.popleft()
        if len(q) >= self._limit:
            return JSONResponse(
                status_code=429,
                content=error_payload(429, "RATE_LIMITED", "请求过于频繁，请稍后再试",
                                     request_id=getattr(request.state, "request_id", None)),
                headers={"Retry-After": "60", "X-Request-ID": get_request_id()},
            )
        q.append(now)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """v1.6.0 生产安全响应头。

    API 默认 CSP 为 `default-src 'none'`；Swagger/ReDoc 单独放宽，避免开发文档不可用。
    生产环境仅在 HTTPS 前置代理下发送 HSTS，防止本地 HTTP 调试被浏览器缓存强制升级。
    """

    _DOC_PATHS = {"/docs", "/redoc", "/openapi.json"}

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        if not settings.SECURITY_HEADERS_ENABLED:
            return response
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy",
                                   "geolocation=(), microphone=(), camera=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        path = request.url.path
        if path in self._DOC_PATHS or path.startswith("/docs"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
            )
        else:
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if settings.ENVIRONMENT == "production":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """HTTP 指标与结构化访问日志；不记录请求体、令牌或敏感查询参数。"""

    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            elapsed = time.perf_counter() - start
            path = _metric_path(request)
            labels = {"method": request.method, "path": path}
            metrics.inc("http_requests_total", {**labels, "status": str(status)})
            metrics.observe("http_request_duration_seconds", elapsed, labels)
            if status >= 500:
                metrics.inc("http_server_errors_total", labels)
            elif status >= 400:
                metrics.inc("http_client_errors_total", labels)
            user_id = getattr(request.state, "user_id", "") or ""
            logger.info(
                "request method=%s path=%s status=%s duration_ms=%.1f user=%s request_id=%s",
                request.method, path, status, elapsed * 1000, user_id or "-",
                get_request_id(),
            )
            if elapsed * 1000 >= settings.SLOW_REQUEST_MS:
                metrics.inc("http_slow_requests_total", labels)
