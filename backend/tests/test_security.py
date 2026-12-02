"""安全专项：认证、越权、隔离、输入校验、文件安全、审计脱敏。"""
from conftest import auth, login, register
from fastapi.testclient import TestClient
from app.main import app

BASE = "/api/v1"


def _client():
    return TestClient(app)


def _admin(c):
    info = register(c, "sec_admin")
    assert info["role"] == "system_admin"
    return login(c, "sec_admin")["access_token"]


def test_auth_and_token_security():
    with _client() as c:
        admin = _admin(c)
        # 错误密码
        r = c.post(f"{BASE}/auth/login", json={"username": "sec_admin", "password": "wrong"})
        assert r.status_code == 401 and r.json()["error"]["code"] == "BAD_CREDENTIALS"
        # 无效令牌
        r = c.get(f"{BASE}/auth/me", headers={"Authorization": "Bearer invalid.token.here"})
        assert r.status_code == 401
        # 无令牌
        assert c.get(f"{BASE}/auth/me").status_code == 401
        # refresh 轮换与撤销
        tokens = login(c, "sec_admin")
        r = c.post(f"{BASE}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 200
        new_tokens = r.json()
        assert new_tokens["refresh_token"] != tokens["refresh_token"]
        r = c.post(f"{BASE}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
        assert r.status_code == 401
        # 重放检测会撤销该用户全部会话：刚轮换出的访问令牌也必须立即失效，
        # 不能继续用旧 access token 调用登出等受保护接口。
        r = c.post(f"{BASE}/auth/logout", headers=auth(new_tokens["access_token"]))
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "SESSION_REVOKED"
        r = c.post(f"{BASE}/auth/refresh", json={"refresh_token": new_tokens["refresh_token"]})
        assert r.status_code == 401


def test_project_isolation_and_role_enforcement():
    with _client() as c:
        admin = _admin(c)
        editor_info = register(c, "sec_editor")
        editor = login(c, "sec_editor")["access_token"]
        register(c, "sec_outsider")
        outsider = login(c, "sec_outsider")["access_token"]

        r = c.post(f"{BASE}/projects", json={"name": "隔离测试项目", "code": "SEC-PRJ-01"}, headers=auth(admin))
        assert r.status_code == 201
        pid = r.json()["id"]
        # 非成员不可读
        assert c.get(f"{BASE}/projects/{pid}", headers=auth(outsider)).status_code == 403
        # 非成员不可添加成员
        assert c.post(f"{BASE}/projects/{pid}/members", json={"user_id": "x", "role": "owner"},
                      headers=auth(outsider)).status_code == 403
        # 枚举不存在的 ID 返回 404，不泄漏存在性
        assert c.get(f"{BASE}/projects/not-a-real-id", headers=auth(outsider)).status_code == 404
        # 普通用户不能创建模板
        assert c.post(f"{BASE}/templates", json={"template_code": "BAD", "template_name": "x",
                      "field_schema": {"fields": [{"name": "a", "label": "A", "type": "text"}]},
                      "table_layout": {"rows": 1, "cols": 1}}, headers=auth(editor)).status_code == 403
        # 加入为查看者后仍不能写
        editor_uid = editor_info["id"]
        r = c.post(f"{BASE}/projects/{pid}/members", json={"user_id": editor_uid, "role": "viewer"},
                   headers=auth(admin))
        assert r.status_code == 201
        assert c.post(f"{BASE}/projects/{pid}/categories", json={"name": "x"},
                      headers=auth(editor)).status_code == 403
        assert c.get(f"{BASE}/projects/{pid}", headers=auth(editor)).status_code == 200
        # 提升为 editor 后可写
        mid = next(m["id"] for m in c.get(f"{BASE}/projects/{pid}/members", headers=auth(admin)).json()
                   if m["user_id"] == editor_uid)
        assert c.patch(f"{BASE}/projects/{pid}/members/{mid}", json={"role": "editor"},
                       headers=auth(admin)).status_code == 200
        assert c.post(f"{BASE}/projects/{pid}/categories", json={"name": "允许编辑"},
                      headers=auth(editor)).status_code == 201
        # 归档后只读
        assert c.post(f"{BASE}/projects/{pid}/archive", headers=auth(admin)).status_code == 200
        assert c.post(f"{BASE}/projects/{pid}/categories", json={"name": "归档后写"},
                      headers=auth(editor)).status_code == 409
        # 归档解封仅管理员
        assert c.post(f"{BASE}/projects/{pid}/unarchive", headers=auth(editor)).status_code == 403
        assert c.post(f"{BASE}/projects/{pid}/unarchive", headers=auth(admin)).status_code == 200


def test_template_validation_and_version_rules():
    with _client() as c:
        admin = _admin(c)
        bad = {"template_code": "SEC-BAD", "template_name": "无效模板",
               "field_schema": {"fields": [{"name": "a", "label": "A", "type": "select"}]},
               "table_layout": {"rows": 2, "cols": 2,
                                "merges": [{"r1": 0, "c1": 0, "r2": 9, "c2": 9}]}}
        r = c.post(f"{BASE}/templates/validate", json=bad, headers=auth(admin))
        assert r.status_code == 200 and r.json()["valid"] is False
        assert c.post(f"{BASE}/templates", json=bad, headers=auth(admin)).status_code == 422

        good = {"template_code": "SEC-GOOD", "template_name": "有效模板",
                "field_schema": {"fields": [{"name": "a", "label": "A", "type": "text", "required": True}]},
                "table_layout": {"rows": 2, "cols": 2},
                "print_config": {"page_size": "A4", "orientation": "portrait"}}
        r = c.post(f"{BASE}/templates", json=good, headers=auth(admin))
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        assert r.json()["status"] == "published"
        # 新版本递增，历史版本保持
        r = c.post(f"{BASE}/templates/{tid}/versions", json={
            **good, "field_schema": {"fields": [
                {"name": "a", "label": "A", "type": "text"},
                {"name": "b", "label": "B", "type": "number"}]},
            "change_summary": "新增字段"}, headers=auth(admin))
        assert r.status_code == 201 and r.json()["version"] == 2, r.text
        versions = c.get(f"{BASE}/templates/{tid}/versions", headers=auth(admin)).json()
        assert {v["version"] for v in versions} == {1, 2}
        assert sum(1 for v in versions if v["status"] == "published") == 1


def test_input_validation_and_file_safety():
    with _client() as c:
        admin = _admin(c)
        # SQL 注入式搜索参数不应导致 500，也不应泄漏数据
        r = c.get(f"{BASE}/projects", params={"search": "' OR 1=1 --"}, headers=auth(admin))
        assert r.status_code == 200 and r.json()["total"] == 0
        # 分页参数校验
        assert c.get(f"{BASE}/projects", params={"page_size": 9999}, headers=auth(admin)).status_code == 422

        # 无模板时无法创建资料
        assert c.post(f"{BASE}/documents/import/preview",
                      files={"file": ("evil.exe", b"MZ\x00\x00", "application/octet-stream")},
                      headers=auth(admin)).status_code == 400
        # 伪 XLSX（zip bomb 特征/非法路径）被拒绝
        import io, zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../../etc/passwd", "root:x:0:0")
            z.writestr("xl/workbook.xml", "<workbook/>")
        r = c.post(f"{BASE}/documents/import/preview",
                   files={"file": ("evil.xlsx", buf.getvalue(),
                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                   headers=auth(admin))
        assert r.status_code == 400 and r.json()["error"]["code"] == "UNSAFE_XLSX"


def test_audit_no_sensitive_data():
    with _client() as c:
        admin = _admin(c)
        r = c.post(f"{BASE}/projects", json={"name": "审计测试", "code": "SEC-AUDIT"}, headers=auth(admin))
        pid = r.json()["id"]
        logs = c.get(f"{BASE}/projects/{pid}/audit-logs", headers=auth(admin))
        assert logs.status_code == 200
        text = logs.text
        assert "password" not in text.lower() and "StrongPass123" not in text
        assert "access_token" not in text and "refresh_token" not in text
        assert any(x["action"] == "project.create" for x in logs.json()["items"])
