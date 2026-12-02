"""v1.5 多租户与商业安全：真实数据库对抗测试。

默认在本机 Python 3.13 + SQLite 运行；PostgreSQL 专属的 FOR UPDATE 语义由
现有 test_postgres_concurrency.py 覆盖，本文件的用例在两种数据库上均可执行。
"""
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.errors import ApiError
from app.models.document import Document, DocumentMigration
from app.models.export import ExportJob
from app.models.migration_job import MigrationJob, MigrationJobItem
from app.models.product import (
    ExportBatch, GenerationJob, GenerationJobItem, OnboardingState,
)
from app.models.project import Project, ProjectMember
from app.models.user import Organization, User
from app.schemas.product import ExportBatchIn, GenerationJobIn
from app.services import (
    export_batch_service, generation_service, migration_job_service,
    organization_service,
)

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


def _uid(c, token):
    return c.get(f"{BASE}/auth/me", headers=_auth(token)).json()["id"]


def _org(c, sys_token, code):
    r = c.post(f"{BASE}/organizations", json={"name": f"{code} 企业", "code": code},
               headers=_auth(sys_token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _add(c, sys_token, org_id, user_id, role="member"):
    r = c.post(f"{BASE}/organizations/{org_id}/members", json={
        "user_id": user_id, "role": role, "direct": True}, headers=_auth(sys_token))
    assert r.status_code == 201, r.text
    return r.json()


def _template(c, token, code, fields=None):
    r = c.post(f"{BASE}/templates", json={
        "template_code": code, "template_name": f"{code} 模板",
        "field_schema": {"fields": fields or [
            {"name": "a", "label": "A", "type": "text", "required": True}]},
        "table_layout": {"rows": 3, "cols": 3}, "visibility": "public",
        "publish": True, "project_type": "住宅", "document_type": "检验批",
    }, headers=_auth(token))
    assert r.status_code == 201, r.text
    tpl = r.json()
    detail = c.get(f"{BASE}/templates/{tpl['id']}", headers=_auth(token)).json()
    return tpl, detail["versions"][0]


def _project(c, token, code, org_id=None):
    payload = {"name": f"{code} 工程", "code": code, "project_type": "住宅"}
    if org_id:
        payload["organization_id"] = org_id
    r = c.post(f"{BASE}/projects", json=payload, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _doc(c, token, pid, ver_id, title):
    r = c.post(f"{BASE}/projects/{pid}/documents", json={
        "template_version_id": ver_id, "title": title}, headers=_auth(token))
    assert r.status_code == 201, r.text
    return r.json()


def _fill(c, token, doc, **data):
    r = c.post(f"{BASE}/documents/{doc['id']}/save", json={
        "version": doc["version"], "data": data, "cells": {}, "reason": "测试填充"},
        headers=_auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _member_id(c, token, pid, user_id):
    rows = c.get(f"{BASE}/projects/{pid}/members", headers=_auth(token)).json()
    return next(m["id"] for m in rows if m["user_id"] == user_id)


def _bootstrap(c, prefix, viewer=True):
    """系统管理员建组织；非管理员 owner 建工程；可选 viewer 项目成员。"""
    _register(c, f"{prefix}_sys")
    sys_token = _login(c, f"{prefix}_sys")
    org_id = _org(c, sys_token, f"{prefix.upper()}-ORG")
    _register(c, f"{prefix}_owner")
    owner = _login(c, f"{prefix}_owner")
    owner_id = _uid(c, owner)
    _add(c, sys_token, org_id, owner_id, "admin")
    # 公开且已发布的模板只能由系统管理员创建；组织 owner 复用它建资料。
    _, ver = _template(c, sys_token, f"{prefix}-TPL")
    pid = _project(c, owner, f"{prefix}-PRJ", org_id)
    data = {"sys": sys_token, "org": org_id, "owner": owner, "owner_id": owner_id,
            "ver": ver, "pid": pid}
    if viewer:
        _register(c, f"{prefix}_viewer")
        viewer_token = _login(c, f"{prefix}_viewer")
        viewer_id = _uid(c, viewer_token)
        _add(c, sys_token, org_id, viewer_id, "member")
        member = c.post(f"{BASE}/projects/{pid}/members", json={
            "user_id": viewer_id, "role": "viewer"}, headers=_auth(owner))
        assert member.status_code == 201, member.text
        data.update(viewer=viewer_token, viewer_id=viewer_id, viewer_member=member.json())
    return data


def _document_count():
    with SessionLocal() as db:
        return db.execute(select(func.count(Document.id))).scalar_one()


def _job(job_id):
    with SessionLocal() as db:
        job = db.get(GenerationJob, job_id)
        return {"status": job.status, "error": job.error,
                "succeeded_count": job.succeeded_count}


def _batch(batch_id):
    with SessionLocal() as db:
        batch = db.get(ExportBatch, batch_id)
        return {"status": batch.status, "error": batch.error,
                "file_path": batch.file_path}


def test_non_admin_viewer_exports_and_revocation_blocks_download(client):
    s = _bootstrap(client, "vexp")
    doc = _doc(client, s["owner"], s["pid"], s["ver"]["id"], "批量导出资料")
    _fill(client, s["owner"], doc, a="已填写")
    viewer_headers = _auth(s["viewer"])

    # 非 system_admin 的第二用户必须具备 export 能力才能创建批量导出。
    r = client.post(f"{BASE}/projects/{s['pid']}/export-batches", json={
        "export_format": "xlsx", "document_ids": [doc["id"]]}, headers=viewer_headers)
    assert r.status_code == 201, r.text
    batch = r.json()
    assert batch["created_by"] == s["viewer_id"]
    detail = client.get(f"{BASE}/projects/{s['pid']}/export-batches/{batch['id']}",
                        headers=viewer_headers)
    assert detail.status_code == 200 and detail.json()["status"] in {
        "completed", "partial_failed"}, detail.text

    url = f"{BASE}/projects/{s['pid']}/export-batches/{batch['id']}/download"
    assert client.get(url, headers=viewer_headers).status_code == 200

    # 撤销 export 能力：下载与再次创建都必须立即失败，不能靠前端隐藏。
    patched = client.patch(
        f"{BASE}/projects/{s['pid']}/members/{s['viewer_member']['id']}", json={
            "role": "viewer", "permissions": {"export": False}},
        headers=_auth(s["owner"]))
    assert patched.status_code == 200, patched.text
    denied = client.get(url, headers=viewer_headers)
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "INSUFFICIENT_PERMISSION"
    create = client.post(f"{BASE}/projects/{s['pid']}/export-batches", json={
        "export_format": "pdf", "document_ids": [doc["id"]]}, headers=viewer_headers)
    assert create.status_code == 403, create.text


def test_cross_tenant_idor_on_project_batch_and_onboarding(client):
    s = _bootstrap(client, "idor")
    doc = _doc(client, s["owner"], s["pid"], s["ver"]["id"], "隔离资料")
    batch = client.post(f"{BASE}/projects/{s['pid']}/export-batches", json={
        "export_format": "pdf", "document_ids": [doc["id"]]},
        headers=_auth(s["owner"])).json()
    _register(client, "idor_outsider")
    outsider = _login(client, "idor_outsider")

    for path in (f"{BASE}/projects/{s['pid']}/documents",
                 f"{BASE}/projects/{s['pid']}/export-batches",
                 f"{BASE}/projects/{s['pid']}/export-batches/{batch['id']}",
                 f"{BASE}/projects/{s['pid']}/export-batches/{batch['id']}/download"):
        resp = client.get(path, headers=_auth(outsider))
        assert resp.status_code == 403, (path, resp.status_code, resp.text)

    # onboarding 的组织 ID 来自请求参数：不得把他人组织 ID 落到自己记录上。
    assert client.get(f"{BASE}/onboarding", params={"organization_id": s["org"]},
                      headers=_auth(outsider)).status_code == 403
    marked = client.post(f"{BASE}/onboarding/steps", json={
        "step": "try_export", "completed": True, "organization_id": s["org"]},
        headers=_auth(outsider))
    assert marked.status_code == 403, marked.text
    with SessionLocal() as db:
        rows = db.execute(select(OnboardingState).where(
            OnboardingState.user_id == _uid(client, outsider))).scalars().all()
        assert all(row.organization_id != s["org"] for row in rows)


def test_generation_job_denied_after_project_member_removed(client):
    s = _bootstrap(client, "rmem", viewer=False)
    _register(client, "rmem_editor")
    editor = _login(client, "rmem_editor")
    editor_id = _uid(client, editor)
    _add(client, s["sys"], s["org"], editor_id, "member")
    member = client.post(f"{BASE}/projects/{s['pid']}/members", json={
        "user_id": editor_id, "role": "editor"}, headers=_auth(s["owner"]))
    assert member.status_code == 201, member.text

    # 先入队（直接使用服务，避免 TestClient 的后台任务立即执行）。
    with SessionLocal() as db:
        user = db.get(User, editor_id)
        job, created = generation_service.create_job(
            db, user, s["pid"], GenerationJobIn(
                template_version_id=s["ver"]["id"], count=1, title_prefix="不应生成-"))
        assert created is True
        job_id = job.id
    before = _document_count()

    removed = client.delete(f"{BASE}/projects/{s['pid']}/members/{member.json()['id']}",
                            headers=_auth(s["owner"]))
    assert removed.status_code == 200, removed.text

    generation_service.run_job(job_id)
    assert _job(job_id)["status"] == "failed"
    assert "TENANT_GUARD_DENIED" in _job(job_id)["error"]
    assert _document_count() == before


def test_export_batch_denied_after_org_disabled(client):
    s = _bootstrap(client, "dorg")
    doc = _doc(client, s["owner"], s["pid"], s["ver"]["id"], "禁用组织资料")
    with SessionLocal() as db:
        user = db.get(User, s["owner_id"])
        batch, created = export_batch_service.create_batch(
            db, user, s["pid"], ExportBatchIn(
                export_format="pdf", document_ids=[doc["id"]]))
        assert created is True
        batch_id = batch.id
    with SessionLocal() as db:
        org = db.get(Organization, s["org"])
        org.status = "disabled"
        db.add(org)
        db.commit()

    export_batch_service.run_batch(batch_id)
    state = _batch(batch_id)
    assert state["status"] == "failed" and not state["file_path"]
    assert "TENANT_GUARD_DENIED" in state["error"]
    assert "ORGANIZATION" in state["error"]
    with SessionLocal() as db:
        assert db.execute(select(func.count(ExportJob.id))).scalar_one() == 0


def test_migration_job_denied_after_project_archived(client):
    s = _bootstrap(client, "arch")
    doc = _doc(client, s["owner"], s["pid"], s["ver"]["id"], "归档工程资料")
    with SessionLocal() as db:
        job = MigrationJob(
            project_id=s["pid"], target_template_version_id=s["ver"]["id"],
            status="queued", total_count=1, created_by=s["owner_id"], timeout_seconds=1800)
        db.add(job)
        db.flush()
        db.add(MigrationJobItem(job_id=job.id, document_id=doc["id"],
                                document_version=1, status="pending"))
        db.commit()
        job_id = job.id

    archived = client.post(f"{BASE}/projects/{s['pid']}/archive",
                           headers=_auth(s["owner"]))
    assert archived.status_code == 200, archived.text
    with SessionLocal() as db:
        assert db.get(Document, doc["id"]).version == 1

    result = migration_job_service.execute_job(job_id)
    assert result.status == "failed", result.status
    assert "TENANT_GUARD_DENIED:TENANT_PROJECT_ARCHIVED" in result.error, result.error
    with SessionLocal() as db:
        assert db.execute(select(func.count(DocumentMigration.id))).scalar_one() == 0
        assert db.get(Document, doc["id"]).version == 1


def test_async_job_denied_when_creator_is_deactivated(client):
    s = _bootstrap(client, "inact")
    doc = _doc(client, s["owner"], s["pid"], s["ver"]["id"], "停用创建者资料")
    with SessionLocal() as db:
        user = db.get(User, s["owner_id"])
        batch, _ = export_batch_service.create_batch(
            db, user, s["pid"], ExportBatchIn(
                export_format="pdf", document_ids=[doc["id"]]))
        batch_id = batch.id
        user.is_active = False
        db.add(user)
        db.commit()

    export_batch_service.run_batch(batch_id)
    state = _batch(batch_id)
    assert state["status"] == "failed" and state["error"].endswith("TENANT_USER_INACTIVE")


def test_role_downgrade_is_effective_for_api_and_queued_job(client):
    s = _bootstrap(client, "role")
    _register(client, "role_editor")
    editor = _login(client, "role_editor")
    editor_id = _uid(client, editor)
    _add(client, s["sys"], s["org"], editor_id, "member")
    member = client.post(f"{BASE}/projects/{s['pid']}/members", json={
        "user_id": editor_id, "role": "editor"}, headers=_auth(s["owner"]))
    assert member.status_code == 201, member.text

    body = {"template_version_id": s["ver"]["id"], "count": 1,
            "idempotency_key": "role-key-1"}
    assert client.post(f"{BASE}/projects/{s['pid']}/generation-jobs", json=body,
                       headers=_auth(editor)).status_code == 201

    with SessionLocal() as db:
        user = db.get(User, editor_id)
        job, created = generation_service.create_job(
            db, user, s["pid"], GenerationJobIn(
                template_version_id=s["ver"]["id"], count=1, title_prefix="降级后-"))
        assert created is True
        job_id = job.id
    before = _document_count()

    patched = client.patch(f"{BASE}/projects/{s['pid']}/members/{member.json()['id']}",
                           json={"role": "viewer", "permissions": {}},
                           headers=_auth(s["owner"]))
    assert patched.status_code == 200, patched.text
    denied = client.post(f"{BASE}/projects/{s['pid']}/generation-jobs", json={
        "template_version_id": s["ver"]["id"], "count": 1}, headers=_auth(editor))
    assert denied.status_code == 403, denied.text

    generation_service.run_job(job_id)
    assert _job(job_id)["status"] == "failed"
    assert _document_count() == before


def test_idempotency_keys_do_not_duplicate_jobs(client):
    s = _bootstrap(client, "idem", viewer=False)
    _, target = _template(client, s["sys"], "IDEM-DST", [
        {"name": "a", "label": "A", "type": "text"},
        {"name": "b", "label": "B", "type": "text"}])
    doc = _doc(client, s["owner"], s["pid"], s["ver"]["id"], "幂等资料")
    payload = {"template_version_id": s["ver"]["id"], "count": 2,
               "title_prefix": "幂等-", "idempotency_key": "idem-gen-1"}
    first = client.post(f"{BASE}/projects/{s['pid']}/generation-jobs", json=payload,
                        headers=_auth(s["owner"]))
    assert first.status_code == 201, first.text
    job_id = first.json()["id"]
    second = client.post(f"{BASE}/projects/{s['pid']}/generation-jobs", json=payload,
                         headers=_auth(s["owner"]))
    assert second.status_code == 201 and second.json()["id"] == job_id
    with SessionLocal() as db:
        assert db.execute(select(func.count(GenerationJob.id))).scalar_one() == 1
        assert db.execute(select(func.count(GenerationJobItem.id))).scalar_one() == 2

    mig = {"target_template_version_id": target["id"],
           "document_ids": [doc["id"]], "idempotency_key": "idem-mig-1",
           "auto_start": False}
    r1 = client.post(f"{BASE}/projects/{s['pid']}/migration-jobs", json=mig,
                     headers=_auth(s["owner"]))
    assert r1.status_code == 201, r1.text
    r2 = client.post(f"{BASE}/projects/{s['pid']}/migration-jobs", json=mig,
                     headers=_auth(s["owner"]))
    assert r2.status_code == 201 and r2.json()["job"]["id"] == r1.json()["job"]["id"]
    with SessionLocal() as db:
        assert db.execute(select(func.count(MigrationJob.id))).scalar_one() == 1


def test_quota_concurrency_and_policy_below_usage(client):
    s = _bootstrap(client, "quota", viewer=False)
    # 已有 1 个工程，先把上限设到低于当前用量必须失败。
    low = client.put(f"{BASE}/organizations/{s['org']}/quota",
                     json={"max_projects": 0, "enabled": True},
                     headers=_auth(s["owner"]))
    assert low.status_code == 409, low.text
    assert low.json()["error"]["code"] == "QUOTA_BELOW_USAGE"

    policy = client.put(f"{BASE}/organizations/{s['org']}/quota",
                        json={"max_projects": 2, "enabled": True},
                        headers=_auth(s["owner"]))
    assert policy.status_code == 200, policy.text

    barrier = threading.Barrier(5)

    def create_one(index):
        barrier.wait(timeout=20)
        db = SessionLocal()
        try:
            # 配额临界区必须是事务首个写入语句；锁持有到 INSERT 提交。
            organization_service.check_quota(db, s["org"], "projects")
            code = f"QUOTA-CONC-{index}"
            project = Project(name=code, code=code, owner_id=s["owner_id"],
                              organization_id=s["org"], basic_info={}, status="active")
            db.add(project)
            db.flush()
            db.add(ProjectMember(project_id=project.id, user_id=s["owner_id"],
                                 role="owner"))
            organization_service.record_usage(
                db, "project.create", 1, s["org"], project.id)
            db.commit()
            return 201
        except ApiError as exc:
            db.rollback()
            return exc.status_code
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=5) as pool:
        statuses = [f.result(timeout=30) for f in
                    [pool.submit(create_one, i) for i in range(5)]]
    assert statuses.count(201) == 1, statuses
    assert statuses.count(402) == 4, statuses
    with SessionLocal() as db:
        assert db.execute(select(func.count(Project.id)).where(
            Project.organization_id == s["org"])).scalar_one() == 2
