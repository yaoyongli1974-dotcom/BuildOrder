#!/usr/bin/env python3
"""v1.5.2 外部/部署后安全校验：HTTPS、证书链、安全响应头、CORS 与会话 Cookie。

只做只读请求，不修改业务数据。输出 JSON 证据到 --json-out；
未提供正式域名或缺少凭据时明确返回 NOT_VERIFIED，不能把本地自签结果当作公网验收。

用法：
    python3 scripts/verify_public_security.py \
        --base-url https://build.example.com \
        --http-url http://build.example.com \
        --json-out /tmp/opencode/evidence/public_security.json

    # 本地隔离环境（自签证书）：
    python3 scripts/verify_public_security.py --base-url https://127.0.0.1:8443 \
        --insecure --json-out /tmp/opencode/evidence/local_security.json
"""
from __future__ import annotations

import argparse
import http.client
import json
import socket
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PASS, FAIL, NOT_VERIFIED = "PASS", "FAIL", "NOT_VERIFIED"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _tls_probe(host: str, port: int, insecure: bool) -> dict:
    context = ssl.create_default_context()
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=10) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert() or {}
                return {
                    "status": PASS,
                    "protocol": tls.version(),
                    "cipher": tls.cipher()[0] if tls.cipher() else None,
                    "subject": dict(x[0] for x in cert.get("subject", [])),
                    "issuer": dict(x[0] for x in cert.get("issuer", [])),
                    "not_after": cert.get("notAfter"),
                    "verify_mode": "disabled-local-only" if insecure else "verified",
                }
    except Exception as exc:
        return {"status": FAIL, "detail": f"{type(exc).__name__}: {exc}"}


def _request(url: str, *, method: str = "GET", headers: dict | None = None,
             insecure: bool = False, timeout: int = 15) -> tuple[int, dict, bytes]:
    context = ssl.create_default_context()
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read(1024 * 64)
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read(1024 * 64)


def _security_headers(headers: dict) -> dict:
    checks: dict[str, dict] = {}
    hsts = headers.get("strict-transport-security", "")
    checks["hsts"] = {
        "status": PASS if "max-age=" in hsts and int(
            [p for p in hsts.split(";") if "max-age" in p][0].split("=")[1]) >= 31536000 else FAIL,
        "value": hsts,
    }
    csp = headers.get("content-security-policy", "")
    required = ("default-src", "object-src", "frame-ancestors", "base-uri")
    checks["csp"] = {
        "status": PASS if all(item in csp for item in required) else FAIL,
        "value": csp,
    }
    checks["nosniff"] = {
        "status": PASS if headers.get("x-content-type-options") == "nosniff" else FAIL,
        "value": headers.get("x-content-type-options", ""),
    }
    checks["frame_options"] = {
        "status": PASS if headers.get("x-frame-options", "").upper() in {"DENY", "SAMEORIGIN"} else FAIL,
        "value": headers.get("x-frame-options", ""),
    }
    checks["referrer_policy"] = {
        "status": PASS if headers.get("referrer-policy") else FAIL,
        "value": headers.get("referrer-policy", ""),
    }
    checks["permissions_policy"] = {
        "status": PASS if headers.get("permissions-policy") else FAIL,
        "value": headers.get("permissions-policy", ""),
    }
    return checks


def _cookie_checks(headers: dict, insecure: bool) -> dict:
    raw = headers.get("set-cookie", "")
    if not raw:
        return {"status": NOT_VERIFIED, "detail": "登录响应未下发 Cookie（可能未启用 Cookie 会话）"}
    parts = [item.strip() for item in raw.split("\n") if item.strip()]
    result = {
        "status": PASS,
        "cookies": len(parts),
        "http_only": any("httponly" in p.lower() for p in parts),
        "secure": any("secure" in p.lower() for p in parts),
        "same_site": any("samesite=" in p.lower() for p in parts),
    }
    if not result["http_only"]:
        result["status"] = FAIL
    if not insecure and not result["secure"]:
        result["status"] = FAIL
    if not result["same_site"]:
        result["status"] = FAIL
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="筑序公网/部署后安全校验")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--http-url", default="")
    parser.add_argument("--username", default="")
    parser.add_argument("--password", default="")
    parser.add_argument("--insecure", action="store_true", help="仅本地自签环境")
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()

    parsed = urllib.parse.urlsplit(args.base_url)
    if parsed.scheme != "https" or not parsed.hostname:
        print("base-url 必须是 https:// 地址", file=sys.stderr)
        return 2
    report: dict = {"checked_at": _now(), "base_url": args.base_url,
                    "insecure_local": args.insecure, "checks": {}, "overall": PASS}

    report["checks"]["tls"] = _tls_probe(parsed.hostname, parsed.port or 443, args.insecure)
    try:
        status, headers, _ = _request(args.base_url + "/", insecure=args.insecure)
        report["checks"]["https_page"] = {"status": PASS if status == 200 else FAIL,
                                          "http_status": status}
        report["checks"]["headers"] = _security_headers(headers)
    except Exception as exc:
        report["checks"]["https_page"] = {"status": FAIL, "detail": f"{type(exc).__name__}: {exc}"}

    if args.http_url:
        http_parsed = urllib.parse.urlsplit(args.http_url)
        import http.client as _http
        conn = _http.HTTPConnection(http_parsed.hostname, http_parsed.port or 80, timeout=15)
        conn.request("HEAD", "/")
        resp = conn.getresponse()
        resp.read()
        conn.close()
        location = resp.getheader("Location", "")
        report["checks"]["http_redirect"] = {
            "status": PASS if resp.status in {301, 302, 307, 308} and location.startswith("https://") else FAIL,
            "http_status": resp.status, "location": location,
        }

    try:
        status, headers, _ = _request(
            args.base_url + "/api/v1/auth/login", method="OPTIONS", insecure=args.insecure,
            headers={"Origin": "https://evil.example",
                     "Access-Control-Request-Method": "POST",
                     "Access-Control-Request-Headers": "content-type"})
        allow = headers.get("access-control-allow-origin", "")
        report["checks"]["cors_evil_origin"] = {
            "status": PASS if allow not in {"*", "https://evil.example"} else FAIL,
            "http_status": status, "allow_origin": allow,
        }
    except Exception as exc:
        report["checks"]["cors_evil_origin"] = {"status": FAIL, "detail": str(exc)}

    if args.username and args.password:
        body = json.dumps({"username": args.username, "password": args.password,
                           "cookie_session": True}).encode()
        import http.client as _hc
        context = ssl.create_default_context()
        if args.insecure:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        conn = _hc.HTTPSConnection(parsed.hostname, parsed.port or 443, context=context, timeout=15)
        conn.request("POST", "/api/v1/auth/login", body=body,
                     headers={"Content-Type": "application/json",
                              "Origin": args.base_url})
        resp = conn.getresponse()
        raw_headers = {k.lower(): v for k, v in resp.getheaders() if k.lower() != "set-cookie"}
        cookies = [v for k, v in resp.getheaders() if k.lower() == "set-cookie"]
        raw_headers["set-cookie"] = "\n".join(cookies)
        resp.read()
        conn.close()
        report["checks"]["login_status"] = {"status": PASS if resp.status == 200 else FAIL,
                                            "http_status": resp.status}
        report["checks"]["session_cookie"] = _cookie_checks(raw_headers, args.insecure)
    else:
        report["checks"]["session_cookie"] = {
            "status": NOT_VERIFIED, "detail": "未提供测试账号，无法验证 Cookie 属性"}

    statuses = []
    for value in report["checks"].values():
        if isinstance(value, dict):
            if "status" in value:
                statuses.append(value["status"])
            else:
                statuses.extend(v.get("status") for v in value.values() if isinstance(v, dict))
    if FAIL in statuses:
        report["overall"] = FAIL
    elif NOT_VERIFIED in statuses:
        report["overall"] = NOT_VERIFIED
    else:
        report["overall"] = PASS

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json_out:
        from pathlib import Path
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["overall"] == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
