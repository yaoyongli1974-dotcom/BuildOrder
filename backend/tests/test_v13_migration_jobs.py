"""v1.3 跨模板批量评估与持久化迁移任务测试。"""
from fastapi.testclient import TestClient

from app.main import app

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


def _template(c, token, code, fields, rows=3, cols=3):
    r = c.post(f"{BASE}/templates", json={
        "template_code": code, "template_name": f"{code} 模板",
        "field_schema": {"fields": fields},
        "table_layout": {"rows": rows, "cols": cols, "headerRows": 1},
        "visibility": "public", "publish": True,
        "project_type": "住宅", "document_type": "检验批",
    }, headers=_auth(token))
    assert r.status_code == 201, r.text
    tpl = r.json()
    detail = c.get(f"{BASE}/templates/{tpl['id']}", headers=_auth(token)).json()
    return tpl, detail["versions"][0]


def _project(c, token, code):
    r = c.post(f"{BASE}/projects", json={"name": f"{code} 工程", "code": code,
                                         "project_type": "住宅"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _doc(c, token, pid, ver_id, title):
    r = c.post(f"{BASE}/projects/{pid}/documents", json={
        "template_version_id": ver_id, "title": title}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _save(c, token, did, version, value):
    return c.post(f"{BASE}/documents/{did}/save", json={
        "version": version, "data": {"a": value}, "cells": {"A2": value},
        "reason": "测试保存"}, headers=_auth(token))


def _setup(c, count=3):
    _register(c, "job_admin")
    admin = _login(c, "job_admin")
    src_tpl, src_ver = _template(c, admin, "JOB-SRC", [
        {"name": "a", "label": "A", "type": "text"}])
    dst_tpl, dst_ver = _template(c, admin, "JOB-DST", [
        {"name": "a", "label": "A", "type": "text"},
        {"name": "b", "label": "B", "type": "text"}], rows=4, cols=4)
    pid = _project(c, admin, "JOB-PRJ")
    docs = []
    for index in range(count):
        doc = _doc(c, admin, pid, src_ver["id"], f"资料 {index}")
        assert _save(c, admin, doc["id"], 1, f"值{index}").status_code == 200
        docs.append(doc)
    return admin, src_ver, dst_ver, pid, docs


def test_assessment_is_read_only_and_reports_eligibility():
    with TestClient(app) as c:
        admin, src_ver, dst_ver, pid, docs = _setup(c)
        before = [c.get(f"{BASE}/documents/{d['id']}", headers=_auth(admin)).json()
                  for d in docs]
        r = c.post(f"{BASE}/projects/{pid}/migrations/assess", json={
            "target_template_version_id": dst_ver["id"]}, headers=_auth(admin))
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["summary"]["total"] == 3
        assert data["summary"]["migratable"] == 3
        assert data["summary"]["field_mappings"] >= 3
        assert data["summary"]["eligibility"]["cross_template"] is True
        after = [c.get(f"{BASE}/documents/{d['id']}", headers=_auth(admin)).json()
                 for d in docs]
        assert [b["document"]["version"] for b in before] == [
            a["document"]["version"] for a in after]

        # 非成员不能评估。
        _register(c, "job_outsider")
        outsider = _login(c, "job_outsider")
        r = c.post(f"{BASE}/projects/{pid}/migrations/assess", json={
            "target_template_version_id": dst_ver["id"]}, headers=_auth(outsider))
        assert r.status_code == 403


def test_idempotent_job_executes_all_items_and_is_retry_safe():
    with TestClient(app) as c:
        admin, src_ver, dst_ver, pid, docs = _setup(c)
        payload = {
            "target_template_version_id": dst_ver["id"],
            "idempotency_key": "batch-key-001", "auto_start": False,
        }
        r = c.post(f"{BASE}/projects/{pid}/migration-jobs", json=payload,
                   headers=_auth(admin))
        assert r.status_code == 201, r.text
        job1 = r.json()["job"]
        r2 = c.post(f"{BASE}/projects/{pid}/migration-jobs", json=payload,
                    headers=_auth(admin))
        assert r2.status_code == 201 and r2.json()["job"]["id"] == job1["id"]

        detail = c.get(f"{BASE}/migration-jobs/{job1['id']}", headers=_auth(admin)).json()
        assert detail["item_total"] == 3 and all(
            i["status"] == "pending" for i in detail["items"])

        r = c.post(f"{BASE}/migration-jobs/{job1['id']}/run", headers=_auth(admin))
        assert r.status_code == 200, r.text
        job = r.json()["job"]
        assert job["status"] == "completed" and job["succeeded_count"] == 3
        assert job["progress"] == 100

        # 幂等重复执行不产生重复版本。
        r = c.post(f"{BASE}/migration-jobs/{job1['id']}/run", headers=_auth(admin))
        assert r.status_code == 200 and r.json()["job"]["status"] == "completed"
        for doc in docs:
            d = c.get(f"{BASE}/documents/{doc['id']}", headers=_auth(admin)).json()
            assert d["document"]["template_version_id"] == dst_ver["id"]
            versions = c.get(f"{BASE}/documents/{doc['id']}/versions",
                             headers=_auth(admin)).json()
            assert len(versions) == 3  # v1 创建 + v2 编辑 + v3 迁移，重复执行不新增版本

        detail = c.get(f"{BASE}/migration-jobs/{job1['id']}", headers=_auth(admin)).json()
        assert detail["job"]["succeeded_count"] == 3
        assert {i["status"] for i in detail["items"]} == {"succeeded"}


def test_version_conflict_is_isolated_and_reported():
    with TestClient(app) as c:
        admin, src_ver, dst_ver, pid, docs = _setup(c, count=2)
        job = c.post(f"{BASE}/projects/{pid}/migration-jobs", json={
            "target_template_version_id": dst_ver["id"], "auto_start": False},
            headers=_auth(admin)).json()["job"]
        # 执行前修改其中一份资料，制造版本冲突。
        assert _save(c, admin, docs[0]["id"], 2, "并发修改").status_code == 200
        r = c.post(f"{BASE}/migration-jobs/{job['id']}/run", headers=_auth(admin))
        assert r.status_code == 200, r.text
        job_after = r.json()["job"]
        assert job_after["status"] in {"partial_failed", "failed"}
        assert job_after["conflict_count"] >= 1 and job_after["succeeded_count"] >= 1
        detail = c.get(f"{BASE}/migration-jobs/{job['id']}", headers=_auth(admin)).json()
        statuses = {i["document_id"]: i["status"] for i in detail["items"]}
        assert statuses[docs[0]["id"]] == "conflict"
        assert statuses[docs[1]["id"]] == "succeeded"
        # 冲突资料保持原版本与原模板绑定。
        d0 = c.get(f"{BASE}/documents/{docs[0]['id']}", headers=_auth(admin)).json()
        assert d0["document"]["template_version_id"] == src_ver["id"]


def test_cancel_and_recover_stale_queued_job():
    with TestClient(app) as c:
        admin, src_ver, dst_ver, pid, docs = _setup(c, count=2)
        job = c.post(f"{BASE}/projects/{pid}/migration-jobs", json={
            "target_template_version_id": dst_ver["id"], "auto_start": False},
            headers=_auth(admin)).json()["job"]
        r = c.post(f"{BASE}/migration-jobs/{job['id']}/cancel", headers=_auth(admin))
        assert r.status_code == 200 and r.json()["job"]["status"] == "cancelled"
        detail = c.get(f"{BASE}/migration-jobs/{job['id']}", headers=_auth(admin)).json()
        assert {i["status"] for i in detail["items"]} == {"cancelled"}
        # 取消后恢复：重试被取消资料后重新执行。
        r = c.post(f"{BASE}/migration-jobs/{job['id']}/retry", headers=_auth(admin))
        assert r.status_code == 200 and r.json()["job"]["status"] == "queued"
        r = c.post(f"{BASE}/migration-jobs/{job['id']}/run", headers=_auth(admin))
        assert r.status_code == 200 and r.json()["job"]["status"] == "completed"


def test_cross_project_job_creation_is_forbidden():
    with TestClient(app) as c:
        admin, src_ver, dst_ver, pid, docs = _setup(c, count=1)
        _register(c, "job_other")
        other = _login(c, "job_other")
        other_pid = _project(c, other, "JOB-OTHER")
        r = c.post(f"{BASE}/projects/{other_pid}/migration-jobs", json={
            "target_template_version_id": dst_ver["id"],
            "document_ids": [docs[0]["id"]]}, headers=_auth(other))
        assert r.status_code == 404
