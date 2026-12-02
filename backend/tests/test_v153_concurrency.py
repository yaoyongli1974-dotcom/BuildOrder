"""v1.5.3 并发编辑一致性：多人非重叠编辑合并、重复提交、过期版本。"""
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.database import SessionLocal
from app.main import app
from app.models.document import Document, DocumentVersion
from app.models.template import TemplateVersion
from conftest import auth, login, register
from test_e2e import make_project, make_template


def _document(c: TestClient, token: str, code: str) -> str:
    tid = make_template(c, token, code=f"TPL-{code}")
    pid = make_project(c, token, code=f"PRJ-{code}")
    cat = c.post(f"/api/v1/projects/{pid}/categories", json={
        "name": f"目录 {code}", "code": f"CAT-{code}"}, headers=auth(token)).json()["id"]
    with SessionLocal() as s:
        version_id = s.execute(select(TemplateVersion.id).where(
            TemplateVersion.template_id == tid)).scalar()
    r = c.post(f"/api/v1/projects/{pid}/documents", json={
        "category_id": cat, "template_version_id": version_id,
        "title": f"资料 {code}", "code": f"DOC-{code}"}, headers=auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _save(c: TestClient, token: str, did: str, version: int, **data):
    base = {"date": "2026-12-02", "description": "初始", "amount": 1,
            "quality": "合格", "rows": [{"item": "钢筋", "result": "合格"}]}
    base.update(data)
    return c.post(f"/api/v1/documents/{did}/save", json={
        "version": version, "data": base, "cells": {"A1": base.get("description", "")},
        "reason": "v1.5.3 并发编辑"}, headers=auth(token))


def test_two_users_disjoint_edits_merge_without_data_loss():
    """A 改金额、B 改描述：B 收到 409 后用服务端最新版本合并，双方修改都保留。"""
    with TestClient(app) as c:
        register(c, "v153_merge_admin")
        token = login(c, "v153_merge_admin")["access_token"]
        did = _document(c, token, "MERGE")

        r = _save(c, token, did, 1, amount=99)  # A：只改金额
        assert r.status_code == 200, r.text
        assert r.json()["document"]["version"] == 2

        # B 基于 v1 只改描述 → 过期
        r = _save(c, token, did, 1, description="B 的描述")
        assert r.status_code == 409, r.text
        server = r.json()["error"]["details"]["server_data"]
        assert server["amount"] == 99 and server["description"] == "初始"

        # B 只把本地修改（描述）叠到服务端最新值上，再以 v2 提交
        merged = dict(server)
        merged["description"] = "B 的描述"
        r = c.post(f"/api/v1/documents/{did}/save", json={
            "version": 2, "data": merged, "cells": {"A1": "B 的描述"},
            "reason": "冲突后合并"}, headers=auth(token))
        assert r.status_code == 200, r.text
        assert r.json()["document"]["version"] == 3

        detail = c.get(f"/api/v1/documents/{did}", headers=auth(token)).json()
        # A 的金额与 B 的描述同时存在，没有谁被静默覆盖。
        assert detail["data"]["amount"] == 99
        assert detail["data"]["description"] == "B 的描述"


def test_duplicate_save_same_version_is_rejected_and_not_duplicated():
    with TestClient(app) as c:
        register(c, "v153_dup_admin")
        token = login(c, "v153_dup_admin")["access_token"]
        did = _document(c, token, "DUP")
        first = _save(c, token, did, 1, description="第一次")
        assert first.status_code == 200
        second = _save(c, token, did, 1, description="重复提交")
        assert second.status_code == 409
        assert second.json()["error"]["code"] == "VERSION_CONFLICT"
        with SessionLocal() as s:
            doc = s.get(Document, did)
            rows = s.execute(select(DocumentVersion).where(
                DocumentVersion.document_id == did)).scalars().all()
            assert doc.version == 2
            assert [r.version for r in rows] == [1, 2]
            assert doc.version == len(rows)


def test_stale_client_cannot_overwrite_newer_patch():
    with TestClient(app) as c:
        register(c, "v153_patch_admin")
        token = login(c, "v153_patch_admin")["access_token"]
        did = _document(c, token, "PATCHWIN")
        assert c.patch(f"/api/v1/documents/{did}", json={"status": "editing", "version": 1},
                       headers=auth(token)).status_code == 200
        r = _save(c, token, did, 1, description="旧编辑器")
        assert r.status_code == 409
        detail = c.get(f"/api/v1/documents/{did}", headers=auth(token)).json()
        assert detail["document"]["status"] == "editing"
        assert detail["document"]["version"] == 2


def test_two_workers_cannot_claim_same_migration_job():
    """任务认领使用条件 UPDATE：两个 worker 同时执行只有一个成功。"""
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from test_v13_migration_jobs import _auth, _login, _register, _template, _project, _doc, _save
    from app.core.database import SessionLocal
    from app.services.migration_job_service import _claim_job

    with TestClient(app) as c:
        _register(c, "v153_job_admin")
        admin = _login(c, "v153_job_admin")
        src_tpl, src_ver = _template(c, admin, "V153-JOB-SRC", [
            {"name": "a", "label": "A", "type": "text"}])
        dst_tpl, dst_ver = _template(c, admin, "V153-JOB-DST", [
            {"name": "a", "label": "A", "type": "text"},
            {"name": "b", "label": "B", "type": "text"}], rows=4, cols=4)
        pid = _project(c, admin, "V153-JOB-PRJ")
        doc = _doc(c, admin, pid, src_ver["id"], "任务资料")
        assert _save(c, admin, doc["id"], 1, "值").status_code == 200
        r = c.post(f"/api/v1/projects/{pid}/migration-jobs", json={
            "target_template_version_id": dst_ver["id"], "auto_start": False,
            "idempotency_key": "v153-claim"}, headers=_auth(admin))
        assert r.status_code == 201, r.text
        job_id = r.json()["job"]["id"]

    barrier = threading.Barrier(2)

    def claim() -> bool:
        barrier.wait(timeout=10)
        db = SessionLocal()
        try:
            return _claim_job(db, job_id) is not None
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(claim) for _ in range(2)]
        results = sorted(f.result() for f in futures)
    assert results == [False, True]
