#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Docker/CI 端到端冒烟：只依赖标准库，验证注册、项目、模板、资料、附件、PDF、审计与持久化。

用法：
    python3 scripts/ci_smoke.py bootstrap --base-url http://127.0.0.1:8000 \
        --username ci_admin --password 'StrongPass123!' --bootstrap-token "$TOKEN"
    python3 scripts/ci_smoke.py seed --base-url http://127.0.0.1:8000 --state /tmp/state.json
    python3 scripts/ci_smoke.py verify --base-url http://127.0.0.1:8000 --state /tmp/state.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PASSWORD = "StrongPass123!"
PDF_BYTES = b"%PDF-1.4\n%" + b"zhuxu-ci-attachment\n" * 40 + b"%%EOF\n"


def request(base: str, method: str, path: str, payload=None, token=None,
            headers=None, raw=False):
    url = base.rstrip("/") + path
    body = None
    hdrs = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
            if raw:
                return resp.status, data
            return resp.status, json.loads(data) if data else None
    except urllib.error.HTTPError as exc:
        data = exc.read()
        raise SystemExit(f"{method} {path} -> {exc.code}: {data[:500]!r}") from exc


def bootstrap(args) -> None:
    headers = {"X-Bootstrap-Token": args.bootstrap_token} if args.bootstrap_token else None
    status, user = request(args.base_url, "POST", "/api/v1/auth/register", {
        "username": args.username, "email": f"{args.username}@example.com",
        "password": args.password, "full_name": "CI 管理员",
    }, headers=headers)
    assert status == 201, status
    assert user["role"] == "system_admin", user
    status, tokens = request(args.base_url, "POST", "/api/v1/auth/login", {
        "username": args.username, "password": args.password})
    assert status == 200, status
    state = {"base_url": args.base_url, "username": args.username,
             "token": tokens["access_token"], "refresh_token": tokens["refresh_token"]}
    Path(args.state).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    print(f"bootstrap OK: {args.username} role={user['role']}")


def _upload(base: str, token: str, document_id: str) -> dict:
    boundary = "----zhuxu-ci-boundary"
    parts = [
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="file"; filename="ci-attachment.pdf"\r\n',
        b"Content-Type: application/pdf\r\n\r\n",
        PDF_BYTES,
        f"\r\n--{boundary}--\r\n".encode(),
    ]
    body = b"".join(parts)
    req = urllib.request.Request(
        f"{base.rstrip('/')}/api/v1/documents/{document_id}/attachments",
        data=body, method="POST",
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def seed(args) -> None:
    state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    base, token = state["base_url"], state["token"]

    _, project = request(base, "POST", "/api/v1/projects", {
        "name": "CI 容器联调示例工程", "code": f"CI-PRJ-{int(time.time())}",
        "build_unit": "示例建设单位", "construction_unit": "示例施工单位",
    }, token)
    pid = project["id"]

    _, page = request(base, "GET", "/api/v1/templates?page_size=50", token=token)
    assert page["items"], "没有可用模板，请先执行 import_templates.py"
    tid = version = detail = None
    for item in page["items"]:
        _, candidate = request(base, "GET", f"/api/v1/templates/{item['id']}", token=token)
        candidate_version = candidate["versions"][0]
        rules = candidate_version.get("validation_rules") or {}
        if rules.get("table_rules") or candidate_version.get("formulas"):
            continue
        tid, detail, version = item["id"], candidate, candidate_version
        break
    assert tid and version, "没有适合 CI 冒烟的无表格规则模板"
    version_id = version["id"]
    # 模板必填字段使用明确示例值填充，保证正式 PDF 导出能通过规则校验。
    seed_data = {"date": "2026-12-01", "description": "容器联调保存",
                 "amount": 1, "quality": "合格",
                 "rows": [{"item": "钢筋", "result": "合格"}]}
    for field in (version.get("field_schema") or {}).get("fields", []):
        if not field.get("required") or field.get("autoFill"):
            continue
        name = field.get("name")
        if not name or name in seed_data:
            continue
        ftype = field.get("type")
        if ftype == "date":
            seed_data[name] = "2026-12-01"
        elif ftype in {"number", "integer"}:
            seed_data[name] = 1
        elif ftype in {"select", "multiselect"}:
            options = field.get("options") or []
            first = options[0] if options else ""
            if isinstance(first, dict):
                first = first.get("value", first.get("label", ""))
            seed_data[name] = [first] if ftype == "multiselect" else first
        elif ftype == "checkbox":
            seed_data[name] = True
        elif ftype == "dynamic_table":
            seed_data[name] = []
        else:
            seed_data[name] = "CI 示例内容"

    _, category = request(base, "POST", f"/api/v1/projects/{pid}/categories", {
        "name": "CI 资料目录", "code": "CI-CAT"}, token)
    _, doc = request(base, "POST", f"/api/v1/projects/{pid}/documents", {
        "category_id": category["id"], "template_version_id": version_id,
        "title": "CI 容器联调资料", "code": "CI-DOC-001",
    }, token)
    did = doc["id"]
    _, saved = request(base, "POST", f"/api/v1/documents/{did}/save", {
        "version": 1, "data": seed_data,
        "cells": {"A1": "容器联调", "B2": "持久化验证"}, "reason": "CI 首次保存",
    }, token)
    assert saved["document"]["version"] == 2, saved

    attachment = _upload(base, token, did)
    _, job = request(base, "POST", f"/api/v1/documents/{did}/export/pdf", token=token)
    _, pdf = request(base, "GET", f"/api/v1/exports/{job['id']}", token=token, raw=True)
    assert pdf.startswith(b"%PDF") and b"%%EOF" in pdf[-2048:], "PDF 导出无效"

    state.update({"project_id": pid, "document_id": did,
                  "attachment_id": attachment["id"],
                  "attachment_sha256": hashlib.sha256(PDF_BYTES).hexdigest(),
                  "pdf_size": len(pdf)})
    Path(args.state).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    print(f"seed OK: project={pid} document={did} attachment={attachment['id']} pdf={len(pdf)}B")


def verify(args) -> None:
    state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    base, token = state["base_url"], state["token"]
    _, project = request(base, "GET", f"/api/v1/projects/{state['project_id']}", token=token)
    assert project["name"] == "CI 容器联调示例工程", project
    _, detail = request(base, "GET", f"/api/v1/documents/{state['document_id']}", token=token)
    assert detail["document"]["version"] >= 2, detail
    _, versions = request(base, "GET", f"/api/v1/documents/{state['document_id']}/versions", token=token)
    assert len(versions) >= 2, versions
    _, blob = request(base, "GET", f"/api/v1/attachments/{state['attachment_id']}/download",
                      token=token, raw=True)
    assert hashlib.sha256(blob).hexdigest() == state["attachment_sha256"], "附件校验和变化"
    _, audit = request(base, "GET", f"/api/v1/projects/{state['project_id']}/audit-logs?page_size=100",
                       token=token)
    actions = {row["action"] for row in audit["items"]}
    for required in ("project.create", "document.create", "document.save", "attachment.upload"):
        assert required in actions, (required, actions)
    print(f"verify OK: version={detail['document']['version']} versions={len(versions)} "
          f"attachment_sha256={state['attachment_sha256'][:16]}… audit={len(audit['items'])}")


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("bootstrap")
    for p in (b,):
        p.add_argument("--base-url", default="http://127.0.0.1:8000")
        p.add_argument("--state", default="/tmp/zhuxu-ci-state.json")
    b.add_argument("--username", default="ci_admin")
    b.add_argument("--password", default=PASSWORD)
    b.add_argument("--bootstrap-token", default=os.environ.get("BOOTSTRAP_ADMIN_TOKEN", ""))
    for name in ("seed", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--base-url", default="http://127.0.0.1:8000")
        p.add_argument("--state", default="/tmp/zhuxu-ci-state.json")
    args = parser.parse_args()
    {"bootstrap": bootstrap, "seed": seed, "verify": verify}[args.command](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
