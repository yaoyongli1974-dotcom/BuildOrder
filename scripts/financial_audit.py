#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.6.0 独立账务审计 CLI（只读）。

用法：
    cd backend && python ../scripts/financial_audit.py --json ../docs/evidence/v1.6.0/financial_audit.json
    python scripts/financial_audit.py --fail-on P0 --csv /tmp/findings.csv

退出码：
    0 = 没有达到 --fail-on 阈值的差异
    1 = 存在差异（默认 P0；可用 --fail-on P1/P2/none）
    2 = 审计自身异常（数据库不可用等），不得当作 PASS
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"


def _load_root_env() -> None:
    """允许从仓库根 .env 读取 DATABASE_URL；不打印、不覆盖已有环境变量。"""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key in {"DATABASE_URL", "ENVIRONMENT"}:
            os.environ.setdefault(key, value)


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return os.environ.get("GITHUB_SHA", "")


def main() -> int:
    parser = argparse.ArgumentParser(description="筑序 v1.6.0 独立账务审计（只读）")
    parser.add_argument("--json", dest="json_path", default="")
    parser.add_argument("--csv", dest="csv_path", default="")
    parser.add_argument("--fail-on", choices=["P0", "P1", "P2", "none"], default="P0")
    args = parser.parse_args()

    _load_root_env()
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))
    try:
        from app.core.database import SessionLocal, engine
        from app.services.financial_audit import run_financial_audit, write_csv, write_json
        with SessionLocal() as session:
            report = run_financial_audit(session)
    except Exception as exc:  # fail-closed：审计无法执行绝不能输出 PASS
        print(f"FINANCIAL_AUDIT_ERROR {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    report["git_sha"] = _git_sha()
    report["database_dialect"] = engine.dialect.name
    if args.json_path:
        target = Path(args.json_path)
        if not target.is_absolute():
            target = ROOT / target
        write_json(report, target)
    if args.csv_path:
        target = Path(args.csv_path)
        if not target.is_absolute():
            target = ROOT / target
        write_csv(report, target)

    print(f"FINANCIAL_AUDIT status={report['status']} "
          f"P0={report['severity'].get('P0', 0)} P1={report['severity'].get('P1', 0)} "
          f"counts={report['counts']} sha={report.get('git_sha', '')[:12]}")
    for finding in report["findings"]:
        print(f"  [{finding['severity']}] {finding['code']} "
              f"{finding['entity_type']}={finding['entity_id']} {finding['message']}")
    if args.fail_on == "none":
        return 0
    threshold = {"P0": ("P0",), "P1": ("P0", "P1"), "P2": ("P0", "P1", "P2")}[args.fail_on]
    return 1 if any(report["severity"].get(level, 0) for level in threshold) else 0


if __name__ == "__main__":
    sys.exit(main())
