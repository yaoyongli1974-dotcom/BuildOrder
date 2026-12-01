"""v1.3 增量计算在真实保存/缓存链路中的一致性与失效测试。"""
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.core.database import SessionLocal
from app.models.document import DocumentData, DocumentVersion
from app.services.formula_service import evaluate_formulas

BASE = "/api/v1"


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _register(c, username):
    r = c.post(f"{BASE}/auth/register", json={
        "username": username, "email": f"{username}@example.com",
        "password": "StrongPass123!"})
    assert r.status_code == 201, r.text


def _login(c, username):
    return c.post(f"{BASE}/auth/login", json={
        "username": username, "password": "StrongPass123!"}).json()["access_token"]


def _setup(c):
    _register(c, "inc_admin")
    token = _login(c, "inc_admin")
    r = c.post(f"{BASE}/templates", json={
        "template_code": "INC-T", "template_name": "增量模板",
        "field_schema": {"fields": [{"name": "a", "type": "number"}]},
        "table_layout": {"rows": 10, "cols": 10},
        "formulas": {"C1": "=A1+1", "C2": "=C1*2", "C3": "=SUM(A1:A2)"},
        "publish": True, "visibility": "public"}, headers=_auth(token))
    assert r.status_code == 201, r.text
    ver = c.get(f"{BASE}/templates/{r.json()['id']}",
                headers=_auth(token)).json()["versions"][0]
    pid = c.post(f"{BASE}/projects", json={"name": "增量工程", "code": "INC-P"},
                 headers=_auth(token)).json()["id"]
    doc = c.post(f"{BASE}/projects/{pid}/documents", json={
        "template_version_id": ver["id"], "title": "增量资料"},
        headers=_auth(token)).json()
    return token, doc


def _save(c, token, did, version, cells):
    return c.post(f"{BASE}/documents/{did}/save", json={
        "version": version, "data": {}, "cells": cells}, headers=_auth(token))


def _stored(did):
    with SessionLocal() as session:
        return session.execute(select(DocumentData).where(
            DocumentData.document_id == did)).scalar_one()


def test_save_uses_incremental_cache_and_matches_oracle():
    with TestClient(app) as c:
        token, doc = _setup(c)
        r = _save(c, token, doc["id"], 1, {"A1": "1", "A2": "2"})
        assert r.status_code == 200, r.text
        dd = _stored(doc["id"])
        # 创建时已完成一次全量计算；首次编辑只重算受影响公式。
        assert dd.formula_cache["mode"] == "incremental"
        assert dd.formula_results == {"C1": "2", "C2": "4", "C3": "3"}
        context = dd.formula_context
        assert context

        # 只改 A1：依赖图应只重算 C1/C2/C3，结果与全量 Oracle 一致。
        r = _save(c, token, doc["id"], 2, {"A1": "5", "A2": "2"})
        assert r.status_code == 200, r.text
        dd = _stored(doc["id"])
        assert dd.formula_cache["mode"] == "incremental"
        assert dd.formula_cache["context"] == context
        oracle, errors = evaluate_formulas({"A1": "5", "A2": "2"},
                                           {"C1": "=A1+1", "C2": "=C1*2", "C3": "=SUM(A1:A2)"},
                                           10, 10)
        assert errors == {}
        assert dd.formula_results == oracle == {"C1": "6", "C2": "12", "C3": "7"}

        # 公式覆盖变化必须使上下文失效并全量重算。
        r = c.post(f"{BASE}/documents/{doc['id']}/save", json={
            "version": 3, "data": {"__formulas": {"C2": "=C1+10"}},
            "cells": {"A1": "5", "A2": "2"}}, headers=_auth(token))
        assert r.status_code == 200, r.text
        dd = _stored(doc["id"])
        assert dd.formula_cache["mode"] == "full"
        assert dd.formula_results["C2"] == "16"

        # 历史版本快照保留各自的计算结果，不被新公式污染。
        with SessionLocal() as session:
            versions = session.execute(select(DocumentVersion).where(
                DocumentVersion.document_id == doc["id"])
                .order_by(DocumentVersion.version)).scalars().all()
        assert versions[-2].formula_results["C2"] == "12"
        assert versions[-1].formula_results["C2"] == "16"


def test_restore_recomputes_and_does_not_reuse_stale_cache():
    with TestClient(app) as c:
        token, doc = _setup(c)
        assert _save(c, token, doc["id"], 1, {"A1": "1"}).status_code == 200
        assert _save(c, token, doc["id"], 2, {"A1": "9"}).status_code == 200
        with SessionLocal() as session:
            first = session.execute(select(DocumentVersion).where(
                DocumentVersion.document_id == doc["id"],
                DocumentVersion.version == 2)).scalar_one()
        r = c.post(f"{BASE}/documents/{doc['id']}/restore/{first.id}",
                   headers=_auth(token))
        assert r.status_code == 200, r.text
        dd = _stored(doc["id"])
        assert dd.formula_results["C1"] == "2"  # A1=1 恢复后的正确结果
