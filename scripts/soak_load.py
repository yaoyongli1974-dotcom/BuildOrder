#!/usr/bin/env python3
"""v1.5.4 持续负载与请求分类（可对任意已部署环境运行）。

用法：
    python3 scripts/soak_load.py --base-url http://127.0.0.1:8000 \
        --username admin --password '***' --document-id <id> [--document-id <id> ...] \
        --seconds 1800 --concurrency 8 --output /tmp/soak.json

分类：2xx 成功、409 业务冲突、401 认证失败、429 限流、其他 4xx、5xx、超时、
客户端异常/取消。409 后只重新读取版本并重试一次，不吞冲突、不无条件重试。

v1.5.4：每个并发客户端独立登录，并在 access token 过期（401）时使用自己的
refresh token 轮换一次后重放原请求。这样 30 分钟 soak 不会把正常的令牌到期
误计为业务 401；刷新失败会单独计数并保留最终 401 证据。
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--document-id", action="append", required=True)
    parser.add_argument("--seconds", type=int, default=1800)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--output", default="")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    docs = args.document_id

    class AuthClient:
        """每个并发客户端独立会话；401 时轮换一次 refresh token 并重放。"""

        def __init__(self) -> None:
            login = httpx.post(f"{base}/api/v1/auth/login", json={
                "username": args.username, "password": args.password}, timeout=30)
            login.raise_for_status()
            body = login.json()
            self.access = body["access_token"]
            self.refresh = body.get("refresh_token", "")
            self.client = httpx.Client(base_url=base, timeout=30)
            self.refreshes = 0
            self.refresh_failures = 0
            self.auth_retries = 0

        def _headers(self) -> dict[str, str]:
            return {"Authorization": "Bearer " + self.access}

        def _refresh(self) -> bool:
            if not self.refresh:
                self.refresh_failures += 1
                return False
            resp = self.client.post("/api/v1/auth/refresh",
                                    json={"refresh_token": self.refresh})
            if resp.status_code != 200:
                self.refresh_failures += 1
                return False
            body = resp.json()
            self.access = body["access_token"]
            self.refresh = body.get("refresh_token", self.refresh)
            self.refreshes += 1
            return True

        def request(self, method: str, path: str, **kwargs: object) -> httpx.Response:
            resp = self.client.request(method, path, headers=self._headers(), **kwargs)
            if resp.status_code == 401 and self._refresh():
                self.auth_retries += 1
                resp = self.client.request(method, path, headers=self._headers(), **kwargs)
            return resp

        def close(self) -> None:
            self.client.close()

    sessions: list[AuthClient] = []
    try:
        for _ in range(args.concurrency):
            sessions.append(AuthClient())
    except Exception:
        for session in sessions:
            session.close()
        raise

    stop = threading.Event()
    lock = threading.Lock()
    lat: list[float] = []
    codes: list[int] = []
    timeouts = client_errors = first_conflicts = saves = 0
    started = time.time()

    def worker(seed: int) -> None:
        nonlocal timeouts, client_errors, first_conflicts, saves
        rnd = random.Random(seed)
        chosen = rnd.sample(docs, min(5, len(docs)))
        versions: dict[str, int] = {}
        session = sessions[seed]
        i = 0
        while not stop.is_set():
            i += 1
            d = rnd.choice(chosen)
            t0 = time.perf_counter()
            try:
                if rnd.random() < 0.55:
                    resp = session.request("GET", f"/api/v1/documents/{d}")
                    if resp.status_code == 200:
                        versions[d] = resp.json()["document"]["version"]
                else:
                    if d not in versions:
                        g = session.request("GET", f"/api/v1/documents/{d}")
                        if g.status_code != 200:
                            raise RuntimeError(f"读取版本失败: {g.status_code}")
                        versions[d] = g.json()["document"]["version"]
                    with lock:
                        saves += 1
                    payload = {"version": versions[d],
                               "data": {"date": "2026-12-02", "description": f"soak-{seed}-{i}",
                                        "amount": i, "quality": "合格", "rows": list(range(20))},
                               "cells": {"A1": f"soak-{seed}-{i}"}, "reason": "soak"}
                    resp = session.request("POST", f"/api/v1/documents/{d}/save", json=payload)
                    if resp.status_code == 409:
                        with lock:
                            first_conflicts += 1
                        g = session.request("GET", f"/api/v1/documents/{d}")
                        if g.status_code == 200:
                            versions[d] = g.json()["document"]["version"]
                            payload["version"] = versions[d]
                            resp = session.request(
                                "POST", f"/api/v1/documents/{d}/save", json=payload)
                    if resp.status_code == 200:
                        versions[d] = resp.json()["document"]["version"]
            except httpx.TimeoutException:
                with lock:
                    timeouts += 1
                continue
            except Exception:
                with lock:
                    client_errors += 1
                continue
            with lock:
                lat.append((time.perf_counter() - t0) * 1000)
                codes.append(resp.status_code)
            time.sleep(rnd.uniform(0.005, 0.02))

    try:
        with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            futs = [pool.submit(worker, i) for i in range(args.concurrency)]
            while time.time() - started < args.seconds:
                time.sleep(1)
            stop.set()
            for f in futs:
                f.result()
    finally:
        for session in sessions:
            session.close()
    wall = time.time() - started
    ordered = sorted(lat)
    pct = lambda p: round(ordered[min(len(ordered) - 1, int(len(ordered) * p))], 2) if ordered else None
    total = len(codes) + timeouts + client_errors
    token_refreshes = sum(session.refreshes for session in sessions)
    refresh_failures = sum(session.refresh_failures for session in sessions)
    auth_retries = sum(session.auth_retries for session in sessions)
    result = {
        "base_url": base, "seconds": round(wall, 1), "concurrency": args.concurrency,
        "requests_total": total,
        "success_2xx": sum(1 for c in codes if 200 <= c < 300),
        "business_conflict_409": sum(1 for c in codes if c == 409),
        "unauthorized_401": sum(1 for c in codes if c == 401),
        "rate_limited_429": sum(1 for c in codes if c == 429),
        "other_4xx": sum(1 for c in codes
                         if 400 <= c < 500 and c not in (401, 409, 429)),
        "server_5xx": sum(1 for c in codes if c >= 500),
        "timeouts": timeouts, "client_errors_cancelled": client_errors,
        "saves": saves, "first_conflicts": first_conflicts,
        "token_refreshes": token_refreshes, "refresh_failures": refresh_failures,
        "auth_retries": auth_retries,
        "rps": round(total / wall, 1),
        "p50_ms": pct(0.5), "p95_ms": pct(0.95), "p99_ms": pct(0.99),
        "max_ms": round(ordered[-1], 2) if ordered else None,
    }
    result["success_rate_pct"] = round(result["success_2xx"] / total * 100, 3) if total else 0
    result["business_conflict_rate_pct"] = round(
        result["business_conflict_409"] / total * 100, 3) if total else 0
    result["system_error_rate_pct"] = round(
        (result["server_5xx"] + result["timeouts"] + result["client_errors_cancelled"])
        / total * 100, 3) if total else 0
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["server_5xx"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
