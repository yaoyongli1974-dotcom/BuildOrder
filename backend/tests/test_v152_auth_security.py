"""v1.5.2 认证安全回归：HttpOnly Cookie、CSRF、会话撤销、轮换与过期。

约束：
- Bearer 认证保持兼容（既有用例覆盖）；
- 浏览器 Cookie 会话必须 HttpOnly + SameSite，并对写请求执行双提交 CSRF；
- 登出/重放撤销后访问令牌立即失效，不能继续使用到 exp。
"""
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import create_access_token
from app.main import app
from conftest import auth, login, register

BASE = "/api/v1"


def _cookie_login(c: TestClient, username: str):
    r = c.post(f"{BASE}/auth/login", json={
        "username": username, "password": "StrongPass123!", "cookie_session": True,
    })
    assert r.status_code == 200, r.text
    return r


def _csrf(c: TestClient) -> str:
    return c.cookies.get(settings.AUTH_CSRF_COOKIE) or ""


def test_cookie_session_sets_httponly_and_returns_no_tokens():
    with TestClient(app) as c:
        register(c, "cookie_user")
        r = _cookie_login(c, "cookie_user")
        body = r.json()
        # 浏览器会话不得在响应体回传令牌明文，避免 XSS 从登录响应窃取。
        assert body["access_token"] == ""
        assert body["refresh_token"] == ""
        cookies = r.headers.get_list("set-cookie")
        access = next(x for x in cookies if x.startswith(settings.AUTH_ACCESS_COOKIE + "="))
        refresh = next(x for x in cookies if x.startswith(settings.AUTH_REFRESH_COOKIE + "="))
        csrf = next(x for x in cookies if x.startswith(settings.AUTH_CSRF_COOKIE + "="))
        assert "HttpOnly" in access and "SameSite=lax" in access.replace("samesite", "SameSite")
        assert "HttpOnly" in refresh
        assert "HttpOnly" not in csrf  # 双提交令牌必须可被同源 JS 读取
        assert "Cache-Control" in r.headers and r.headers["Cache-Control"] == "no-store"

        me = c.get(f"{BASE}/auth/me")
        assert me.status_code == 200, me.text
        assert me.json()["username"] == "cookie_user"


def test_cookie_write_requires_csrf_double_submit():
    with TestClient(app) as c:
        register(c, "csrf_user")
        _cookie_login(c, "csrf_user")

        # 缺少请求头：拒绝
        r = c.post(f"{BASE}/auth/logout")
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "CSRF_TOKEN_INVALID"

        # 错误的请求头：拒绝
        r = c.post(f"{BASE}/auth/logout", headers={settings.AUTH_CSRF_HEADER: "forged"})
        assert r.status_code == 403

        # 正确双提交：允许
        r = c.post(f"{BASE}/auth/logout", headers={settings.AUTH_CSRF_HEADER: _csrf(c)})
        assert r.status_code == 200, r.text


def test_cookie_csrf_rejects_foreign_origin(monkeypatch):
    monkeypatch.setattr(settings, "CORS_ORIGINS", "https://app.example.com")
    with TestClient(app) as c:
        register(c, "origin_user")
        _cookie_login(c, "origin_user")
        r = c.post(f"{BASE}/auth/logout", headers={
            settings.AUTH_CSRF_HEADER: _csrf(c),
            "Origin": "https://evil.example",
        })
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "CSRF_ORIGIN_REJECTED"


def test_cookie_refresh_rotation_and_replay_revokes_access():
    with TestClient(app) as c:
        register(c, "cookie_refresh_user")
        _cookie_login(c, "cookie_refresh_user")
        old_csrf = _csrf(c)
        r = c.post(f"{BASE}/auth/refresh", headers={settings.AUTH_CSRF_HEADER: old_csrf})
        assert r.status_code == 200, r.text
        assert r.json()["access_token"] == ""
        # 轮换后 CSRF Cookie 也应更新
        new_csrf = _csrf(c)
        assert new_csrf and new_csrf != old_csrf
        assert c.get(f"{BASE}/auth/me").status_code == 200

        # 用旧 CSRF 令牌重放：CSRF 层先拒绝，不会消耗/撤销会话
        r = c.post(f"{BASE}/auth/refresh", headers={settings.AUTH_CSRF_HEADER: old_csrf})
        assert r.status_code == 403

        # 缺少 CSRF 的 Cookie 刷新必须拒绝
        r = c.post(f"{BASE}/auth/refresh")
        assert r.status_code == 403


def test_refresh_cookie_reuse_revokes_all_sessions_immediately():
    with TestClient(app) as c:
        register(c, "cookie_reuse_user")
        tokens = login(c, "cookie_reuse_user")
        first_refresh = tokens["refresh_token"]
        first_access = tokens["access_token"]

        r = c.post(f"{BASE}/auth/refresh", json={"refresh_token": first_refresh})
        assert r.status_code == 200
        second = r.json()
        assert c.get(f"{BASE}/auth/me", headers=auth(second["access_token"])).status_code == 200

        # 旧 refresh 重放 → 撤销全部会话，新 access 立即 401
        assert c.post(f"{BASE}/auth/refresh",
                      json={"refresh_token": first_refresh}).status_code == 401
        r = c.get(f"{BASE}/auth/me", headers=auth(second["access_token"]))
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "SESSION_REVOKED"
        assert c.get(f"{BASE}/auth/me", headers=auth(first_access)).status_code == 401


def test_logout_revokes_access_token_and_clears_cookies():
    with TestClient(app) as c:
        register(c, "logout_user")
        _cookie_login(c, "logout_user")
        bearer = login(c, "logout_user")["access_token"]
        assert c.get(f"{BASE}/auth/me", headers=auth(bearer)).status_code == 200
        r = c.post(f"{BASE}/auth/logout", headers={
            settings.AUTH_CSRF_HEADER: _csrf(c), **auth(bearer)})
        assert r.status_code == 200
        # 访问令牌绑定会话，登出后立即失效（而不是等 30 分钟过期）
        r = c.get(f"{BASE}/auth/me", headers=auth(bearer))
        assert r.status_code == 401
        # Cookie 已被清除
        assert not c.cookies.get(settings.AUTH_ACCESS_COOKIE)
        assert not c.cookies.get(settings.AUTH_REFRESH_COOKIE)


def test_expired_access_token_is_rejected(monkeypatch):
    with TestClient(app) as c:
        register(c, "expired_user")
        tokens = login(c, "expired_user")
        from app.core.security import decode_token
        payload = decode_token(tokens["access_token"], "access")
        monkeypatch.setattr(settings, "ACCESS_TOKEN_EXPIRE_MINUTES", -1)
        expired = create_access_token(payload["sub"], session_id=payload.get("sid"))
        r = c.get(f"{BASE}/auth/me", headers=auth(expired))
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "INVALID_TOKEN"


def test_login_rotates_session_identifier():
    with TestClient(app) as c:
        register(c, "fixation_user")
        first = login(c, "fixation_user")
        second = login(c, "fixation_user")
        assert first["access_token"] != second["access_token"]
        assert first["refresh_token"] != second["refresh_token"]


def test_production_cookie_is_secure(monkeypatch):
    with TestClient(app) as c:
        register(c, "secure_cookie_user")
        monkeypatch.setattr(settings, "ENVIRONMENT", "production")
        monkeypatch.setattr(settings, "AUTH_COOKIE_SECURE", False)
        r = _cookie_login(c, "secure_cookie_user")
        access = next(x for x in r.headers.get_list("set-cookie")
                      if x.startswith(settings.AUTH_ACCESS_COOKIE + "="))
        assert "Secure" in access
