"""v1.3 文件校验、完整性巡检、孤儿检测与可观测性测试。"""
import os
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.storage import storage
from app.core.database import SessionLocal
from app.models.attachment import Attachment

BASE = "/api/v1"


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _register(c, username):
    r = c.post(f"{BASE}/auth/register", json={
        "username": username, "email": f"{username}@example.com",
        "password": "StrongPass123!", "full_name": username})
    assert r.status_code == 201, r.text
    return r.json()


def _login(c, username):
    r = c.post(f"{BASE}/auth/login", json={
        "username": username, "password": "StrongPass123!"})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _fixture(c, admin):
    r = c.post(f"{BASE}/templates", json={
        "template_code": "FILE-T", "template_name": "文件模板",
        "field_schema": {"fields": [{"name": "a", "type": "text"}]},
        "table_layout": {"rows": 3, "cols": 3}, "publish": True,
        "visibility": "public"}, headers=_auth(admin))
    assert r.status_code == 201, r.text
    ver = c.get(f"{BASE}/templates/{r.json()['id']}",
                headers=_auth(admin)).json()["versions"][0]
    pid = c.post(f"{BASE}/projects", json={"name": "文件工程", "code": "FILE-P"},
                 headers=_auth(admin)).json()["id"]
    doc = c.post(f"{BASE}/projects/{pid}/documents", json={
        "template_version_id": ver["id"], "title": "文件资料"},
        headers=_auth(admin)).json()
    return pid, doc["id"]


def _upload(c, token, did, filename, content, content_type="application/pdf"):
    return c.post(f"{BASE}/documents/{did}/attachments",
                  files={"file": (filename, content, content_type)},
                  headers=_auth(token))


def _stored_path(attachment_id):
    with SessionLocal() as session:
        return session.get(Attachment, attachment_id).relative_path


def test_upload_content_sniffing_and_path_safety():
    with TestClient(app) as c:
        _register(c, "file_admin")
        admin = _login(c, "file_admin")
        pid, did = _fixture(c, admin)
        # 伪造 PDF 扩展名被拒绝。
        r = _upload(c, admin, did, "fake.pdf", b"<script>alert(1)</script>")
        assert r.status_code == 400 and r.json()["error"]["code"] == "FILE_CONTENT_MISMATCH"
        # 合法 PDF 上传成功，物理文件名不含用户可控路径。
        r = _upload(c, admin, did, "../../evil name.pdf", b"%PDF-1.4\n%test\n")
        assert r.status_code == 201, r.text
        att = r.json()
        assert att["original_name"] == "evil name.pdf"
        stored = _stored_path(att["id"])
        assert ".." not in stored and stored.endswith(".pdf")
        assert att["storage_backend"] == "local" and att["storage_status"] == "active"


def test_integrity_missing_hash_orphan_and_repair():
    with TestClient(app) as c:
        _register(c, "integrity_admin")
        admin = _login(c, "integrity_admin")
        pid, did = _fixture(c, admin)
        r = _upload(c, admin, did, "good.pdf", b"%PDF-1.4\n%integrity\n")
        assert r.status_code == 201, r.text
        att = r.json()

        report = c.post(f"{BASE}/storage/integrity/check", params={"project_id": pid},
                        headers=_auth(admin)).json()
        assert report["checked_count"] == 1 and report["missing_count"] == 0

        # 制造缺失文件。
        storage.delete(_stored_path(att["id"]))
        report = c.post(f"{BASE}/storage/integrity/check", params={"project_id": pid},
                        headers=_auth(admin)).json()
        assert report["missing_count"] == 1
        assert report["details"]["missing"][0]["attachment_id"] == att["id"]

        # 修复只标记，不伪造文件。
        r = c.post(f"{BASE}/storage/integrity/reports/{report['id']}/repair-missing",
                   headers=_auth(admin))
        assert r.status_code == 200 and r.json()["marked_missing"] == 1

        # 制造孤儿文件并清理；报告的允许列表之外的路径拒绝删除。
        rel = f"attachments/{pid[:8]}/orphan-test.pdf"
        target = storage.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"%PDF-1.4\n%orphan\n")
        report = c.post(f"{BASE}/storage/integrity/check", params={"project_id": pid},
                        headers=_auth(admin)).json()
        assert rel in report["details"]["orphans"]
        r = c.post(f"{BASE}/storage/integrity/reports/{report['id']}/delete-orphans",
                   json={"paths": ["/etc/passwd"]}, headers=_auth(admin))
        assert r.status_code == 200 and r.json()["deleted"] == []
        assert target.exists()
        r = c.post(f"{BASE}/storage/integrity/reports/{report['id']}/delete-orphans",
                   json={"paths": [rel]}, headers=_auth(admin))
        assert r.status_code == 200 and rel in r.json()["deleted"]
        assert not target.exists()


def test_storage_report_cross_project_isolation():
    with TestClient(app) as c:
        _register(c, "iso_admin")
        admin = _login(c, "iso_admin")
        _register(c, "iso_other")
        other = _login(c, "iso_other")
        pid, did = _fixture(c, admin)
        _upload(c, admin, did, "a.pdf", b"%PDF-1.4\n%iso\n")
        report = c.post(f"{BASE}/storage/integrity/check", params={"project_id": pid},
                        headers=_auth(admin)).json()
        assert c.get(f"{BASE}/storage/integrity/reports/{report['id']}",
                     headers=_auth(other)).status_code == 403
        assert c.post(f"{BASE}/storage/integrity/check",
                      params={"project_id": pid}, headers=_auth(other)).status_code == 403


def test_health_metrics_and_alerts_do_not_leak_secrets():
    with TestClient(app) as c:
        for path in ("/health", "/health/live", "/health/ready", "/health/deps"):
            r = c.get(path)
            assert r.status_code == 200, (path, r.text)
            assert "SECRET" not in r.text and "password" not in r.text.lower()
        r = c.get("/metrics")
        assert r.status_code == 200 and "http_requests_total" in r.text

        _register(c, "ops_admin")
        admin = _login(c, "ops_admin")
        _register(c, "ops_user")
        user = _login(c, "ops_user")
        assert c.get(f"{BASE}/ops/alerts", headers=_auth(user)).status_code == 403
        r = c.get(f"{BASE}/ops/alerts", headers=_auth(admin))
        assert r.status_code == 200 and r.json()["alerts"]
        r = c.get(f"{BASE}/ops/metrics", headers=_auth(admin))
        assert r.status_code == 200 and "counters" in r.json()
