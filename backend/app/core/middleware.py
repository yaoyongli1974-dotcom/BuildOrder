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
    path = getattr(route, "path", None) or request.url.path
    path = _UUID_RE.sub(":id", path)
    return _NUM_RE.sub("/:n", path)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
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
        if request.url.path in {"/health", "/docs", "/openapi.json", "/redoc"}:
            return await call_next(request)
        ip = request.client.host if request.client else "unknown"
        now = time.monotonic()
        q = self._hits[ip]
        while q and q[0] <= now - 60:
            q.popleft()
        if len(q) >= self._limit:
            return JSONResponse(
                status_code=429,
                content=error_payload(429, "RATE_LIMITED", "请求过于频繁，请稍后再试"),
                headers={"Retry-After": "60", "X-Request-ID": get_request_id()},
            )
        q.append(now)
        return await call_next(request)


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
            user = getattr(getattr(request, "state", None), "user", None)
            user_id = getattr(user, "id", "")
            logger.info(
                "request method=%s path=%s status=%s duration_ms=%.1f user=%s request_id=%s",
                request.method, path, status, elapsed * 1000, user_id or "-",
                get_request_id(),
            )
            if elapsed * 1000 >= settings.SLOW_REQUEST_MS:
                metrics.inc("http_slow_requests_total", labels)
