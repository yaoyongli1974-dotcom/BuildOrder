from contextlib import asynccontextmanager

from fastapi import FastAPI, Header
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import api_router
from app.core.config import settings
from app.core.database import init_db
from app.core.errors import (
    api_error_handler, http_error_handler, unexpected_error_handler, validation_error_handler,
)
from app.core.logging_conf import setup_logging
from app.core.middleware import ObservabilityMiddleware, RateLimitMiddleware, RequestContextMiddleware
from app.core import metrics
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
    description="筑序：跨平台 B/S 建筑工程资料编制平台 v1.3 API",
    version="1.3.0",
    docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json",
)

app.add_middleware(RateLimitMiddleware)
app.add_middleware(ObservabilityMiddleware)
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


@app.get("/health", tags=["运维"], summary="健康检查（兼容 v1.0-v1.2）")
def health():
    from sqlalchemy import text
    from app.core.database import engine
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "service": "zhuxu", "version": "1.3.0"}


@app.get("/health/live", tags=["运维"], summary="Liveness：进程存活")
def health_live():
    return {"status": "ok"}


@app.get("/health/ready", tags=["运维"], summary="Readiness：数据库与存储可用")
def health_ready():
    from sqlalchemy import text
    from app.core.database import engine
    from app.services.storage import storage
    checks = {"database": False, "storage": False}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = True
    except Exception:
        checks["database"] = False
    checks["storage"] = storage.healthcheck()
    ready = all(checks.values())
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=200 if ready else 503,
                        content={"status": "ok" if ready else "degraded",
                                 "checks": checks, "version": "1.3.0"})


@app.get("/health/deps", tags=["运维"], summary="依赖健康检查（不泄漏配置）")
def health_deps(db=None):
    from sqlalchemy import func, select, text
    from app.core.database import SessionLocal, engine
    from app.models.migration_job import MigrationJob
    from app.services.storage import storage
    result = {
        "database": {"ok": False},
        "storage": {"ok": storage.healthcheck(), "backend": storage.name},
        "tasks": {"ok": True, "stale": 0, "running": 0},
        "version": "1.3.0",
    }
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        result["database"] = {"ok": True}
    except Exception:
        result["database"] = {"ok": False}
    try:
        with SessionLocal() as session:
            running = session.execute(select(func.count(MigrationJob.id)).where(
                MigrationJob.status.in_(["queued", "running"]))).scalar_one()
            result["tasks"] = {"ok": True, "running": int(running), "stale": 0}
    except Exception:
        result["tasks"] = {"ok": False}
    return result


@app.get("/metrics", tags=["运维"], summary="Prometheus 指标")
def prometheus_metrics(x_metrics_token: str | None = Header(default=None, alias="X-Metrics-Token")):
    import hmac
    from fastapi.responses import PlainTextResponse
    if settings.METRICS_TOKEN:
        if not x_metrics_token or not hmac.compare_digest(x_metrics_token, settings.METRICS_TOKEN):
            from fastapi.responses import JSONResponse
            return JSONResponse(status_code=403, content={"error": {"code": "METRICS_FORBIDDEN"}})
    elif settings.ENVIRONMENT == "production":
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=403, content={"error": {"code": "METRICS_DISABLED"}})
    return PlainTextResponse(metrics.render())


@app.get("/", tags=["运维"])
def root():
    return {"name": settings.PROJECT_NAME, "api": settings.API_PREFIX, "docs": "/docs"}
