"""认证加固回归测试：刷新令牌重放、生产首管理员初始化、上传大小限制。"""
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services import auth_service
from conftest import auth, login, register
from test_e2e import make_project, make_template
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.template import TemplateVersion

BOOTSTRAP = "bootstrap-token-for-tests-0123456789"


def test_refresh_token_reuse_revokes_all_sessions():
    with TestClient(app) as c:
        register(c, "reuse_user")
        tokens = login(c, "reuse_user")
        first = tokens["refresh_token"]
        r = c.post("/api/v1/auth/refresh", json={"refresh_token": first})
        assert r.status_code == 200, r.text
        second = r.json()["refresh_token"]
        assert second != first

        # 旧令牌重放：拒绝并撤销该用户全部活动会话
        r = c.post("/api/v1/auth/refresh", json={"refresh_token": first})
        assert r.status_code == 401, r.text
        assert r.json()["error"]["code"] == "REFRESH_TOKEN_REUSE"

        # 新令牌也已被撤销，必须重新登录
        r = c.post("/api/v1/auth/refresh", json={"refresh_token": second})
        assert r.status_code == 401, r.text
        assert r.json()["error"]["code"] == "REFRESH_TOKEN_REUSE"

        # 重新登录仍可用
        assert login(c, "reuse_user")["access_token"]


def test_production_first_admin_requires_bootstrap_token(monkeypatch):
    monkeypatch.setattr(auth_service.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(auth_service.settings, "BOOTSTRAP_ADMIN_TOKEN", BOOTSTRAP)
    with TestClient(app) as c:
        payload = {"username": "boot_admin", "email": "boot@example.com",
                   "password": "StrongPass123!", "full_name": "初始化管理员"}
        r = c.post("/api/v1/auth/register", json=payload)
        assert r.status_code == 403, r.text
        assert r.json()["error"]["code"] == "BOOTSTRAP_TOKEN_REQUIRED"

        r = c.post("/api/v1/auth/register", json=payload,
                   headers={"X-Bootstrap-Token": "wrong-token"})
        assert r.status_code == 403, r.text
        assert r.json()["error"]["code"] == "BOOTSTRAP_TOKEN_INVALID"

        r = c.post("/api/v1/auth/register", json=payload,
                   headers={"X-Bootstrap-Token": BOOTSTRAP})
        assert r.status_code == 201, r.text
        assert r.json()["role"] == "system_admin"

        # 首个管理员建立后，普通注册不再需要初始化令牌
        r = c.post("/api/v1/auth/register", json={
            "username": "normal_user", "email": "normal@example.com",
            "password": "StrongPass123!", "full_name": "普通用户"})
        assert r.status_code == 201, r.text
        assert r.json()["role"] == "user"


def test_production_without_bootstrap_token_rejects_first_admin(monkeypatch):
    monkeypatch.setattr(auth_service.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(auth_service.settings, "BOOTSTRAP_ADMIN_TOKEN", "")
    with TestClient(app) as c:
        r = c.post("/api/v1/auth/register", json={
            "username": "blocked_admin", "email": "blocked@example.com",
            "password": "StrongPass123!"})
        assert r.status_code == 503, r.text
        assert r.json()["error"]["code"] == "BOOTSTRAP_DISABLED"


def test_upload_size_limit_is_enforced_while_streaming(monkeypatch):
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE", 10)
    with TestClient(app) as c:
        register(c, "upload_admin")
        token = login(c, "upload_admin")["access_token"]
        tid = make_template(c, token, code="TPL-UPLOAD")
        pid = make_project(c, token, code="PRJ-UPLOAD")
        with SessionLocal() as _s:
            version_id = _s.execute(
                select(TemplateVersion.id).where(TemplateVersion.template_id == tid)
            ).scalar()
        r = c.post(f"/api/v1/projects/{pid}/documents", json={
            "template_version_id": version_id, "title": "上传限制资料", "code": "DOC-UPLOAD",
        }, headers=auth(token))
        assert r.status_code == 201, r.text
        did = r.json()["id"]
        r = c.post(f"/api/v1/documents/{did}/attachments",
                   files={"file": ("large.pdf", b"%PDF-1.4\n" + b"x" * 64, "application/pdf")},
                   headers=auth(token))
        assert r.status_code == 413, r.text
        assert r.json()["error"]["code"] == "FILE_TOO_LARGE"
