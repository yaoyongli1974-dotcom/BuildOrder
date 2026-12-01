from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.context import get_request_id


class ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def err(status_code: int, code: str, message: str, details: Any = None):
    raise ApiError(status_code, code, message, details)


def error_payload(status_code: int, code: str, message: str, details: Any = None,
                  request_id: str | None = None) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id or get_request_id(),
            "status_code": status_code,
        }
    }


async def api_error_handler(request: Request, exc: ApiError):
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(exc.status_code, exc.code, exc.message, exc.details,
                                 request_id=getattr(request.state, "request_id", None)),
    )


async def validation_error_handler(request: Request, exc: RequestValidationError):
    details = [
        {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
        for e in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=error_payload(422, "VALIDATION_ERROR", "请求参数校验失败", details,
                                 request_id=getattr(request.state, "request_id", None)),
    )


async def http_error_handler(request: Request, exc: StarletteHTTPException):
    code = {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(
        exc.status_code, "HTTP_ERROR"
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(exc.status_code, code, str(exc.detail),
                                 request_id=getattr(request.state, "request_id", None)),
    )


async def unexpected_error_handler(request: Request, exc: Exception):
    # 不记录异常详情中的敏感信息，仅记录类型与 request_id
    import logging

    rid = getattr(request.state, "request_id", None) or get_request_id()
    logging.getLogger("zhuxu").exception("未处理异常 request_id=%s type=%s", rid, type(exc).__name__)
    # 该处理器运行在用户中间件之外，需自行回写请求 ID 响应头。
    headers = {"X-Request-ID": rid} if rid and rid != "-" else None
    return JSONResponse(
        status_code=500,
        content=error_payload(500, "INTERNAL_ERROR", "服务器内部错误", request_id=rid),
        headers=headers,
    )
