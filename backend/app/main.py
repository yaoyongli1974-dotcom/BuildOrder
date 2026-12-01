from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import api_router
from app.core.config import settings
from app.core.database import init_db
from app.core.errors import (
    api_error_handler, http_error_handler, unexpected_error_handler, validation_error_handler,
)
from app.core.logging_conf import setup_logging
from app.core.middleware import RateLimitMiddleware, RequestContextMiddleware
from app.core.errors import ApiError
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 开发引导：幂等创建表；生产仍以 alembic upgrade head 为准
    init_db()
    yield


app = FastAPI(
    lifespan=lifespan,
    title=settings.PROJECT_NAME,
    description="筑序：跨平台 B/S 建筑工程资料编制平台 MVP API",
    version="1.0.0",
    docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json",
)

app.add_middleware(RateLimitMiddleware)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",")] or ["*"],
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

app.add_exception_handler(ApiError, api_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(StarletteHTTPException, http_error_handler)
app.add_exception_handler(Exception, unexpected_error_handler)

app.include_router(api_router, prefix=settings.API_PREFIX)


@app.get("/health", tags=["运维"], summary="健康检查")
def health():
    from sqlalchemy import text
    from app.core.database import engine
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "service": "zhuxu", "version": "1.0.0"}


@app.get("/", tags=["运维"])
def root():
    return {"name": settings.PROJECT_NAME, "api": settings.API_PREFIX, "docs": "/docs"}
