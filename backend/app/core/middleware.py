import logging
import time
import uuid
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings
from app.core.context import get_request_id, request_id_var
from app.core.errors import error_payload

logger = logging.getLogger("zhuxu")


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
