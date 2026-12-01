"""PostgreSQL 并发保存测试：验证行锁 + 乐观锁不会产生丢失更新。

仅在真实 PostgreSQL 上运行；SQLite 下跳过（SQLite 无 SELECT FOR UPDATE 语义）。
CI 的 postgres 任务必须执行并通过本用例。
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.errors import ApiError
from app.main import app
from app.models.document import Document
from app.models.template import TemplateVersion
from app.models.user import User
from app.schemas.document import DocumentSaveIn
from app.services.document_service import save_document
from conftest import auth, login, register
from test_e2e import make_project, make_template

pytestmark = pytest.mark.skipif(
    not settings.DATABASE_URL.startswith("postgresql"),
    reason="需要真实 PostgreSQL 的 SELECT ... FOR UPDATE 语义",
)

PAYLOAD = {
    "version": 1,
    "data": {"date": "2026-12-01", "description": "并发写入", "amount": 1,
             "quality": "合格", "rows": [{"item": "钢筋", "result": "合格"}]},
    "cells": {"A1": "并发写入"},
    "reason": "并发测试",
}


def test_concurrent_save_returns_one_success_one_conflict():
    with TestClient(app) as client:
        register(client, "pg_concurrent_admin")
        token = login(client, "pg_concurrent_admin")["access_token"]
        tid = make_template(client, token, code="TPL-PG-CONC")
        pid = make_project(client, token, code="PRJ-PG-CONC")
        r = client.post(f"/api/v1/projects/{pid}/categories", json={
            "name": "并发测试目录", "code": "CAT-PG"}, headers=auth(token))
        assert r.status_code == 201, r.text
        cat = r.json()["id"]
        with SessionLocal() as s:
            version_id = s.execute(
                select(TemplateVersion.id).where(TemplateVersion.template_id == tid)
            ).scalar()
        r = client.post(f"/api/v1/projects/{pid}/documents", json={
            "category_id": cat, "template_version_id": version_id,
            "title": "并发保存资料", "code": "DOC-PG-CONC",
        }, headers=auth(token))
        assert r.status_code == 201, r.text
        did = r.json()["id"]
        with SessionLocal() as s:
            uid = s.execute(
                select(User.id).where(User.username == "pg_concurrent_admin")
            ).scalar()

    barrier = threading.Barrier(2)

    def save_once() -> int:
        db = SessionLocal()
        try:
            user = db.get(User, uid)
            doc = db.get(Document, did)
            barrier.wait(timeout=10)
            try:
                save_document(db, user, doc, DocumentSaveIn(**PAYLOAD))
                return 200
            except ApiError as exc:
                db.rollback()
                return exc.status_code
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(f.result() for f in [pool.submit(save_once) for _ in range(2)])

    assert statuses == [200, 409], statuses

    with TestClient(app) as c:
        detail = c.get(f"/api/v1/documents/{did}", headers=auth(token))
        assert detail.status_code == 200
        assert detail.json()["document"]["version"] == 2
        versions = c.get(f"/api/v1/documents/{did}/versions", headers=auth(token)).json()
        numbers = [v["version"] for v in versions]
        assert numbers == [2, 1], numbers
        assert len(numbers) == len(set(numbers))



def test_concurrent_template_migration_one_success_one_conflict():
    from app.models.document import DocumentMigration
    from app.services import migration_service

    with TestClient(app) as client:
        register(client, "pg_mig_admin")
        token = login(client, "pg_mig_admin")["access_token"]
        payload = {
            "template_code": "TPL-PG-MIG", "template_name": "并发迁移模板",
            "category": "测试", "professional_type": "建筑", "applicable_region": "示例",
            "standard_reference": "示例", "source_note": "测试",
            "description": "测试", "field_schema": {"fields": [
                {"name": "a", "label": "A", "type": "text", "required": True}]},
            "table_layout": {"rows": 3, "cols": 3, "merges": []},
            "validation_rules": {}, "print_config": {}, "publish": True,
        }
        r = client.post("/api/v1/templates", json=payload, headers=auth(token))
        assert r.status_code == 201, r.text
        tid = r.json()["id"]
        versions = client.get(f"/api/v1/templates/{tid}/versions", headers=auth(token)).json()
        source_id = versions[0]["id"]
        pid = make_project(client, token, code="PRJ-PG-MIG")
        r = client.post(f"/api/v1/projects/{pid}/categories", json={
            "name": "并发迁移目录"}, headers=auth(token))
        cat = r.json()["id"]
        r = client.post(f"/api/v1/projects/{pid}/documents", json={
            "category_id": cat, "template_version_id": source_id,
            "title": "并发迁移资料"}, headers=auth(token))
        assert r.status_code == 201, r.text
        did = r.json()["id"]
        r = client.post(f"/api/v1/documents/{did}/save", json={
            "version": 1, "data": {"a": "历史"}, "cells": {"A2": "历史"}},
            headers=auth(token))
        assert r.status_code == 200, r.text

        r = client.post(f"/api/v1/templates/{tid}/versions", json={
            "field_schema": {"fields": [
                {"name": "a", "label": "A", "type": "text", "required": True},
                {"name": "b", "label": "B", "type": "text", "default": "默认"}]},
            "table_layout": {"rows": 3, "cols": 3, "merges": []},
            "validation_rules": {}, "print_config": {}, "publish": True,
            "change_summary": "新增字段",
        }, headers=auth(token))
        assert r.status_code == 201, r.text
        target_id = r.json()["id"]
        with SessionLocal() as s:
            uid = s.execute(select(User.id).where(
                User.username == "pg_mig_admin")).scalar()

    barrier = threading.Barrier(2)

    def migrate_once() -> int:
        db = SessionLocal()
        try:
            user = db.get(User, uid)
            doc = db.get(Document, did)
            barrier.wait(timeout=10)
            try:
                migration_service.run(db, user, doc, target_id, {}, 2, "并发迁移")
                return 200
            except ApiError as exc:
                db.rollback()
                return exc.status_code
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(f.result() for f in [pool.submit(migrate_once) for _ in range(2)])

    assert statuses == [200, 409], statuses
    with SessionLocal() as s:
        doc = s.get(Document, did)
        assert doc.template_version_id == target_id
        assert doc.version == 3
        migrations = list(s.execute(select(DocumentMigration).where(
            DocumentMigration.document_id == did)).scalars())
        assert len(migrations) == 1 and migrations[0].migration_status == "completed"
        assert migrations[0].migration_mapping == {}
