#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 templates/starter/*.json 通过真实后端 API 导入系统（仅标准库）。

流程：
1. POST {base_url}/api/v1/auth/login 获取 access_token；
2. GET  {base_url}/api/v1/templates?search=<template_code> 判断模板是否已存在；
3. POST {base_url}/api/v1/templates 创建模板（需系统管理员令牌，payload.publish=true）；
4. 输出统计；任一模板失败或登录失败时以非零退出码结束。

用法：
    python3 scripts/import_templates.py --base-url http://127.0.0.1:8000 \
        --username admin --password '你的密码'
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "templates" / "starter"


class ApiFailure(RuntimeError):
    """后端返回了非 2xx 响应。"""

    def __init__(self, status: int, message: str, code: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code


def api_request(
    api_root: str,
    method: str,
    path: str,
    *,
    token: str | None = None,
    payload: dict | None = None,
    timeout: float = 15.0,
) -> Any:
    """调用后端 JSON API，返回解析后的 JSON；失败时抛出 ApiFailure。"""
    url = f"{api_root}{path}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        code, message = "", ""
        try:
            parsed = json.loads(raw)
            error = parsed.get("error") or parsed
            code = str(error.get("code", ""))
            message = str(error.get("message", raw))
        except (json.JSONDecodeError, AttributeError):
            message = raw.strip() or exc.reason
        raise ApiFailure(exc.code, message, code) from exc
    except urllib.error.URLError as exc:
        raise ApiFailure(0, f"无法连接后端 {url}: {exc.reason}") from exc
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ApiFailure(0, f"后端返回的不是合法 JSON: {url}") from exc


def template_exists(api_root: str, token: str, code: str, timeout: float) -> bool:
    """分页检索模板编码；已存在则不再创建，保证脚本可重复执行。"""
    page = 1
    while True:
        query = urllib.parse.urlencode({"search": code, "page": page, "page_size": 200})
        result = api_request(api_root, "GET", f"/templates?{query}", token=token, timeout=timeout)
        for item in result.get("items", []):
            if item.get("template_code") == code:
                return True
        if page >= int(result.get("pages", 1)):
            return False
        page += 1


def main() -> int:
    parser = argparse.ArgumentParser(description="导入筑序原创示例模板（系统管理员）")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="后端根地址，如 http://127.0.0.1:8000")
    parser.add_argument("--username", required=True, help="系统管理员用户名（首个注册用户）")
    parser.add_argument("--password", required=True, help="系统管理员密码")
    parser.add_argument("--dir", default=str(DEFAULT_DIR), help="模板 JSON 所在目录")
    parser.add_argument("--timeout", type=float, default=15.0, help="单次 HTTP 超时秒数")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    api_root = base if base.endswith("/api/v1") else f"{base}/api/v1"

    files = sorted(Path(args.dir).glob("*.json"))
    if not files:
        print(f"[FAIL] 模板目录中没有 JSON 文件: {args.dir}", file=sys.stderr)
        return 2

    try:
        login = api_request(
            api_root, "POST", "/auth/login",
            payload={"username": args.username, "password": args.password},
            timeout=args.timeout,
        )
        token = login["access_token"]
    except (ApiFailure, KeyError, TypeError) as exc:
        print(f"[FAIL] 登录失败: {exc}", file=sys.stderr)
        return 1
    print(f"登录成功：{args.username}")

    created = skipped = failed = 0
    for path in files:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            code = payload["template_code"]
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
            failed += 1
            print(f"[FAIL] {path.name}: 模板文件无效（{exc}）")
            continue
        try:
            if template_exists(api_root, token, code, args.timeout):
                skipped += 1
                print(f"[SKIP] {path.name}: 已存在 {code}")
                continue
            api_request(api_root, "POST", "/templates", token=token, payload=payload, timeout=args.timeout)
            created += 1
            print(f"[ OK ] {path.name}: 已创建并发布 {code}")
        except ApiFailure as exc:
            if exc.status == 409:
                skipped += 1
                print(f"[SKIP] {path.name}: 已存在 {code}（并发创建）")
            else:
                failed += 1
                print(f"[FAIL] {path.name}: {exc.status} {exc.code} {exc}")

    print(f"导入完成：成功 {created}，跳过 {skipped}，失败 {failed}，合计 {len(files)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
