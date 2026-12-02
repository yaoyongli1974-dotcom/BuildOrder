"""v1.5.2 并发一致性：8/16/32/64 并发保存、有限重试与 soak。

结论口径：
- 同版本并发保存产生 409 是乐观锁的正常行为；本用例要求所有 409 都携带
  server_version/server_data，且客户端有限次重试后最终成功；
- 任何成功写入都必须递增版本且不丢失其他写者的数据，禁止用关闭乐观锁或
  无条件重试来“消除”冲突；
- 仅真实 PostgreSQL 执行（SQLite 无 SELECT ... FOR UPDATE 行锁语义）。
"""
from __future__ import annotations

import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import metrics
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.errors import ApiError
from app.main import app
from app.models.document import Document, DocumentVersion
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


def _payload(version: int, marker: str) -> DocumentSaveIn:
    return DocumentSaveIn(
        version=version,
        data={"date": "2026-12-02", "description": marker, "amount": 1,
              "quality": "合格", "rows": [{"item": "钢筋", "result": "合格"}]},
        cells={"A1": marker},
        reason=f"并发写入 {marker}",
    )


def _make_document(client: TestClient, token: str, code: str, username: str) -> tuple[str, str]:
    tid = make_template(client, token, code=f"TPL-{code}")
    pid = make_project(client, token, code=f"PRJ-{code}")
    cat = client.post(f"/api/v1/projects/{pid}/categories", json={
        "name": f"并发目录 {code}", "code": f"CAT-{code}"}, headers=auth(token)).json()["id"]
    with SessionLocal() as s:
        version_id = s.execute(select(TemplateVersion.id).where(
            TemplateVersion.template_id == tid)).scalar()
    r = client.post(f"/api/v1/projects/{pid}/documents", json={
        "category_id": cat, "template_version_id": version_id,
        "title": f"并发资料 {code}", "code": f"DOC-{code}"}, headers=auth(token))
    assert r.status_code == 201, r.text
    with SessionLocal() as s:
        uid = s.execute(select(User.id).where(User.username == username)).scalar()
    return r.json()["id"], uid


def _run_concurrent(did: str, uid: str, workers: int) -> dict:
    barrier = threading.Barrier(workers)
    successes: list[tuple[int, str]] = []
    conflicts: list[dict] = []
    failures: list[str] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        marker = f"w{index}"
        for attempt in range(50):
            if attempt == 0:
                # 先同步再取连接：避免 32/64 线程同时占用连接池导致 barrier 超时。
                barrier.wait(timeout=30)
            db = SessionLocal()
            try:
                user = db.get(User, uid)
                doc = db.get(Document, did)
                try:
                    saved, _ = save_document(db, user, doc, _payload(doc.version, f"{marker}-{attempt}"))
                    with lock:
                        successes.append((saved.version, f"{marker}-{attempt}"))
                    return
                except ApiError as exc:
                    db.rollback()
                    if exc.status_code != 409:
                        with lock:
                            failures.append(f"status={exc.status_code} code={exc.code}")
                        return
                    with lock:
                        conflicts.append(exc.details or {})
                    # 客户端退避：避免所有冲突请求在同一毫秒重放形成系统性竞争。
                    # 这是有界重试，且每次重新读取服务器版本，不是无条件覆盖。
                    time.sleep(random.uniform(0.004, 0.02) * min(attempt + 1, 10))
            finally:
                db.close()
        with lock:
            failures.append(f"{marker} 超过有限重试次数")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(worker, range(workers)))
    return {"successes": successes, "conflicts": conflicts, "failures": failures}


def test_concurrent_saves_8_16_32_64_preserve_every_write():
    with TestClient(app) as client:
        register(client, "v152_conc_admin")
        token = login(client, "v152_conc_admin")["access_token"]

        for workers in (8, 16, 32, 64):
            did, uid = _make_document(client, token, f"N{workers}", "v152_conc_admin")
            started = time.perf_counter()
            result = _run_concurrent(did, uid, workers)
            elapsed = time.perf_counter() - started

            assert not result["failures"], result["failures"]
            assert len(result["successes"]) == workers, (workers, result["successes"])
            versions = sorted(v for v, _ in result["successes"])
            assert versions == list(range(2, workers + 2)), versions
            assert len(set(versions)) == workers
            for conflict in result["conflicts"]:
                # 正常版本冲突必须可诊断，且不能泄露为 500。
                assert conflict.get("conflict_type") == "stale_version"
                assert conflict.get("server_version") is not None
                assert "server_data" in conflict and "server_cells" in conflict
                assert conflict.get("client_version") is not None

            with SessionLocal() as s:
                doc = s.get(Document, did)
                versions_rows = s.execute(select(DocumentVersion).where(
                    DocumentVersion.document_id == did).order_by(DocumentVersion.version)).scalars().all()
                assert doc.version == workers + 1
                assert [v.version for v in versions_rows] == list(range(1, workers + 2))
                # 每个成功写入都对应唯一版本；最终内容属于最后一个成功写入者。
                final_marker = dict(result["successes"])[doc.version]
                assert doc.version == max(v for v, _ in result["successes"])
                assert versions_rows[-1].data["description"] == final_marker

            print(f"concurrency={workers} elapsed={elapsed:.3f}s "
                  f"conflicts={len(result['conflicts'])} success={workers}")

    snapshot = metrics.snapshot()["counters"]
    assert any(k.startswith("document_save_conflicts_total") for k in snapshot)
    assert any(k.startswith("document_save_success_total") for k in snapshot)


def test_stale_save_never_overwrites_server_data():
    with TestClient(app) as client:
        register(client, "v152_stale_admin")
        token = login(client, "v152_stale_admin")["access_token"]
        did, _ = _make_document(client, token, "STALE", "v152_stale_admin")
        headers = auth(token)
        r = client.post(f"/api/v1/documents/{did}/save", json={
            "version": 1, "data": {"date": "2026-12-02", "description": "服务器最新",
                                   "amount": 1, "quality": "合格",
                                   "rows": [{"item": "钢筋", "result": "合格"}]},
            "cells": {"A1": "服务器最新"}}, headers=headers)
        assert r.status_code == 200, r.text

        r = client.post(f"/api/v1/documents/{did}/save", json={
            "version": 1, "data": {"date": "2026-12-02", "description": "过期本地",
                                   "amount": 1, "quality": "合格",
                                   "rows": [{"item": "钢筋", "result": "合格"}]},
            "cells": {"A1": "过期本地"}}, headers=headers)
        assert r.status_code == 409, r.text
        body = r.json()["error"]
        assert body["code"] == "VERSION_CONFLICT"
        assert body["details"]["server_version"] == 2
        assert body["details"]["server_data"]["description"] == "服务器最新"

        detail = client.get(f"/api/v1/documents/{did}", headers=headers)
        assert detail.json()["data"]["description"] == "服务器最新"
        assert detail.json()["document"]["version"] == 2


def test_patch_status_supports_optional_optimistic_version():
    with TestClient(app) as client:
        register(client, "v152_patch_admin")
        token = login(client, "v152_patch_admin")["access_token"]
        did, _ = _make_document(client, token, "PATCH", "v152_patch_admin")
        headers = auth(token)
        r = client.patch(f"/api/v1/documents/{did}", json={"status": "editing", "version": 1},
                         headers=headers)
        assert r.status_code == 200, r.text
        assert r.json()["version"] == 2
        r = client.patch(f"/api/v1/documents/{did}", json={"status": "completed", "version": 1},
                         headers=headers)
        assert r.status_code == 409, r.text
        assert r.json()["error"]["details"]["server_version"] == 2


def test_soak_concurrent_saves_no_5xx_and_no_lost_update():
    duration = float(os.environ.get("V152_SOAK_SECONDS", "5"))
    if duration <= 0:
        pytest.skip("V152_SOAK_SECONDS=0 显式跳过 soak")
    with TestClient(app) as client:
        register(client, "v152_soak_admin")
        token = login(client, "v152_soak_admin")["access_token"]
        did, uid = _make_document(client, token, "SOAK", "v152_soak_admin")

    deadline = time.monotonic() + duration
    total = {"attempts": 0, "success": 0, "conflict": 0, "failure": 0}
    lock = threading.Lock()

    def worker(index: int) -> None:
        marker = f"s{index}"
        round_no = 0
        while time.monotonic() < deadline:
            round_no += 1
            db = SessionLocal()
            try:
                user = db.get(User, uid)
                doc = db.get(Document, did)
                try:
                    save_document(db, user, doc, _payload(doc.version, f"{marker}-{round_no}"))
                    with lock:
                        total["attempts"] += 1
                        total["success"] += 1
                except ApiError as exc:
                    db.rollback()
                    with lock:
                        total["attempts"] += 1
                        if exc.status_code == 409:
                            total["conflict"] += 1
                        else:
                            total["failure"] += 1
                # 模拟真实客户端编辑间隔，避免把全部请求压成同一毫秒。
                time.sleep(0.002 + (index % 5) * 0.001)
            finally:
                db.close()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(worker, range(8)))

    assert total["failure"] == 0, total
    assert total["attempts"] > 0
    with SessionLocal() as s:
        doc = s.get(Document, did)
        rows = s.execute(select(DocumentVersion).where(
            DocumentVersion.document_id == did)).scalars().all()
        assert doc.version == len(rows)
        assert len({r.version for r in rows}) == len(rows)
    print(f"soak {duration:.0f}s {total}")
