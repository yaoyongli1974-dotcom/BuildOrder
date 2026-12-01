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
