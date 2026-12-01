"""v1.3 可观测性：日志脱敏、Prometheus 文本格式、依赖健康真实状态。"""
from fastapi.testclient import TestClient

from app.core import metrics
from app.core.logging_conf import redact
from app.main import app

BASE = "/api/v1"


def test_redaction_covers_common_secret_shapes():
    samples = [
        "password=hunter2",
        'password: "hunter2"',
        '{"password": "hunter2", "user": "a"}',
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig",
        "api_key=abc123 secret=xyz",
        "DATABASE_URL=postgresql://zhuxu:p%40ss@db:5432/zhuxu",
        "aws_secret_access_key=AKIAEXAMPLE",
        "refresh_token=rt_123456",
    ]
    out = "\n".join(redact(s) for s in samples)
    for secret in ("hunter2", "eyJhbGciOiJIUzI1NiJ9.payload.sig", "abc123",
                   "xyz", "p%40ss", "AKIAEXAMPLE", "rt_123456"):
        assert secret not in out, (secret, out)
    assert "user" in out  # 非敏感字段保留，便于排障


def test_metrics_render_one_type_per_name_and_escape_labels():
    metrics.inc("v13_render_total", {"path": 'a"b\nc'})
    metrics.inc("v13_render_total", {"path": "other"})
    rendered = metrics.render()
    assert rendered.count("# TYPE v13_render_total counter") == 1
    assert 'path="a\\"b\\nc"' in rendered
    # 直方图标签值需转义且 bucket 单调。
    metrics.observe("v13_render_seconds", 0.02, {"route": "x"})
    rendered = metrics.render()
    assert rendered.count("# TYPE v13_render_seconds histogram") == 1
    assert "v13_render_seconds_bucket" in rendered


def test_health_deps_reports_503_for_stale_jobs():
    from app.core.database import SessionLocal
    from app.models.migration_job import MigrationJob
    with TestClient(app) as c:
        assert c.get("/health/live").status_code == 200
        assert c.get("/health/ready").status_code == 200
        r = c.post(f"{BASE}/auth/register", json={
            "username": "health_admin", "email": "health_admin@example.com",
            "password": "StrongPass123!", "full_name": "health"})
        assert r.status_code == 201
        token = c.post(f"{BASE}/auth/login", json={
            "username": "health_admin", "password": "StrongPass123!"}).json()["access_token"]
        project = c.post(f"{BASE}/projects", json={
            "name": "健康工程", "code": "HEALTH-P1"},
            headers={"Authorization": f"Bearer {token}"}).json()
        with SessionLocal() as session:
            job = MigrationJob(project_id=project["id"],
                               target_template_version_id="v-stale",
                               status="running", total_count=1, created_by="u-stale")
            session.add(job)
            session.commit()
            job_id = job.id
        r = c.get("/health/deps")
        assert r.status_code == 503, r.text
        body = r.json()
        assert body["tasks"]["stale"] >= 1 and body["status"] == "degraded"
        with SessionLocal() as session:
            session.delete(session.get(MigrationJob, job_id))
            session.commit()


def test_middleware_logging_survives_expired_user_instance():
    """事务回滚会 expire request.state.user；访问日志不得因此抛错或重置连接。"""
    import asyncio
    from types import SimpleNamespace
    from starlette.responses import Response
    from app.core.middleware import ObservabilityMiddleware

    class ExpiredUser:
        def __getattr__(self, name):
            raise RuntimeError("DetachedInstanceError")

    request = SimpleNamespace(
        state=SimpleNamespace(user=ExpiredUser(), user_id="u-123", username="tester"),
        method="GET", headers={}, scope={}, url=SimpleNamespace(path="/x"),
    )

    async def call_next(_request):
        return Response(status_code=200)

    response = asyncio.run(ObservabilityMiddleware(app=None).dispatch(request, call_next))
    assert response.status_code == 200


def test_audit_falls_back_when_user_instance_expired():
    from types import SimpleNamespace
    from app.core.database import SessionLocal
    from app.core.audit import record_audit

    class ExpiredUser:
        def __getattr__(self, name):
            raise RuntimeError("DetachedInstanceError")

    request = SimpleNamespace(
        state=SimpleNamespace(user=ExpiredUser(), user_id="u-fallback", username="fallback"),
        client=SimpleNamespace(host="127.0.0.1"),
    )
    with SessionLocal() as db:
        entry = record_audit(db, request, "test.rollback_safety", "user", "x")
        db.commit()
        assert entry.actor_id == "u-fallback"
        assert entry.actor_name == "fallback"


def test_unhandled_error_payload_carries_request_id_without_details():
    from fastapi import APIRouter

    router = APIRouter()

    @router.get("/v13-boom")
    def _boom():
        raise RuntimeError("secret-detail-should-not-leak")

    app.include_router(router)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            r = client.get("/v13-boom", headers={"X-Request-ID": "rid-test-123"})
        assert r.status_code == 500
        body = r.json()["error"]
        assert body["code"] == "INTERNAL_ERROR"
        assert body["request_id"] == "rid-test-123"
        assert r.headers.get("X-Request-ID") == "rid-test-123"
        assert "secret-detail-should-not-leak" not in r.text
    finally:
        app.router.routes = [x for x in app.router.routes
                             if getattr(x, "path", None) != "/v13-boom"]


def test_trusted_proxy_ip_uses_rightmost_hop():
    from app.core.middleware import trusted_proxy_client_ip

    assert trusted_proxy_client_ip("1.2.3.4") == "1.2.3.4"
    # 客户端伪造的左侧值必须被忽略，取最近代理追加的真实地址。
    assert trusted_proxy_client_ip("6.6.6.6, 10.0.0.5") == "10.0.0.5"
    assert trusted_proxy_client_ip(" 6.6.6.6 , 10.0.0.5 , ") == "10.0.0.5"
    assert trusted_proxy_client_ip("") == ""
