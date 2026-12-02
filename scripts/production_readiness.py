#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.6.0 生产准入检查：把证据清单变成可执行门禁。

manifest.json 中每个检查项必须给出 status（PASS/FAIL/NOT_VERIFIED/CONDITIONAL）
和 evidence（仓库内相对路径）。PASS 但证据文件缺失、为空、SHA 不一致、外部交易
未验证，都会阻断 PRODUCTION READY。

用法：
    python scripts/production_readiness.py --json /tmp/readiness.json
    python scripts/production_readiness.py --require-production-ready   # Tag/Release 阻断
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EVIDENCE = ROOT / "docs" / "evidence" / "v1.6.0"
REQUIRED = ["code", "migration", "ci", "security", "real_payment", "real_ai_billing",
            "disaster_recovery", "financial_audit", "release_gate"]
EXTERNAL = {"real_payment", "real_ai_billing", "disaster_recovery"}
ALLOWED = {"PASS", "FAIL", "NOT_VERIFIED", "CONDITIONAL"}


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
            stderr=subprocess.DEVNULL).strip()
    except Exception:
        return os.environ.get("GITHUB_SHA", "").strip()


def _git_dirty() -> bool:
    """工作树有未提交修改时，本地证据不能声称对应某个 Git SHA。"""
    try:
        out = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=ROOT, text=True,
            stderr=subprocess.DEVNULL)
        return bool(out.strip())
    except Exception:
        return False


def _evidence_ok(raw: str, evidence_dir: Path) -> tuple[bool, str]:
    if not raw:
        return False, "未提供证据路径"
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    try:
        path.resolve().relative_to(ROOT.resolve())
    except ValueError:
        return False, "证据路径必须位于仓库内"
    if not path.exists() or not path.is_file():
        return False, f"证据文件不存在：{raw}"
    if path.stat().st_size <= 0:
        return False, f"证据文件为空：{raw}"
    return True, ""


def evaluate(manifest: dict, evidence_dir: Path) -> dict:
    checks = manifest.get("checks") or []
    if not isinstance(checks, list):
        checks = []
    by_id = {}
    problems: list[str] = []
    for item in checks:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("id") or "").strip()
        if not cid:
            continue
        status = str(item.get("status") or "").strip().upper()
        if status not in ALLOWED:
            status = "FAIL"
            problems.append(f"检查项 {cid} 状态非法")
        entry = {"id": cid, "status": status, "reason": str(item.get("reason") or ""),
                 "evidence": str(item.get("evidence") or "")}
        if status == "PASS":
            ok, why = _evidence_ok(entry["evidence"], evidence_dir)
            if not ok:
                entry["status"] = "FAIL"
                entry["reason"] = (entry["reason"] + "；" if entry["reason"] else "") + why
                problems.append(f"{cid}: {why}")
        by_id[cid] = entry

    for cid in REQUIRED:
        if cid not in by_id:
            by_id[cid] = {"id": cid, "status": "FAIL", "reason": "缺少必需检查项",
                          "evidence": ""}
            problems.append(f"缺少必需检查项 {cid}")

    failed = [c["id"] for c in by_id.values() if c["status"] == "FAIL"]
    not_verified = [c["id"] for c in by_id.values() if c["status"] in {"NOT_VERIFIED", "CONDITIONAL"}]
    production_ready = all(by_id.get(cid, {}).get("status") == "PASS" for cid in REQUIRED)
    blockers = []
    if failed:
        blockers.append("失败检查项：" + ", ".join(sorted(failed)))
    if not_verified:
        blockers.append("未验证/有条件项：" + ", ".join(sorted(not_verified)))
    for cid in sorted(EXTERNAL):
        if by_id.get(cid, {}).get("status") != "PASS":
            blockers.append(f"外部证据缺失：{cid}")

    sha = _git_sha()
    dirty = _git_dirty()
    manifest_sha = str(manifest.get("git_sha") or "").strip()
    expected_sha = (os.environ.get("GITHUB_SHA") or "").strip()
    sha_ok = bool(sha) and (not manifest_sha or manifest_sha == sha)
    if expected_sha and manifest_sha and manifest_sha != expected_sha:
        sha_ok = False
        blockers.append(f"证据 SHA {manifest_sha[:12]} 与 CI SHA {expected_sha[:12]} 不一致")
        production_ready = False
    if not sha_ok:
        blockers.append("无法证明证据与当前 Git SHA 一致")
        production_ready = False
    if dirty:
        blockers.append("工作树存在未提交修改，本地证据不能对应已提交 Git SHA")
        production_ready = False

    return {
        "version": str(manifest.get("version") or ""),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "current_git_sha": sha,
        "manifest_git_sha": manifest_sha,
        "dirty_worktree": dirty,
        "sha_consistent": sha_ok and not dirty,
        "checks": [by_id[cid] for cid in sorted(by_id)],
        "failed": sorted(failed),
        "not_verified": sorted(not_verified),
        "blockers": sorted(set(blockers)),
        "production_ready": production_ready,
        "verdict": "PRODUCTION READY" if production_ready else "CONDITIONAL PASS / FAIL",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="筑序 v1.6.0 生产准入门禁")
    parser.add_argument("--evidence-dir", default=str(DEFAULT_EVIDENCE))
    parser.add_argument("--json", dest="json_path", default="")
    parser.add_argument("--require-production-ready", action="store_true")
    args = parser.parse_args()
    evidence_dir = Path(args.evidence_dir)
    if not evidence_dir.is_absolute():
        evidence_dir = ROOT / evidence_dir
    manifest_path = evidence_dir / "manifest.json"
    if not manifest_path.exists():
        print(f"PRODUCTION_READINESS_ERROR 缺少 {manifest_path.relative_to(ROOT)}", file=sys.stderr)
        return 2
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"PRODUCTION_READINESS_ERROR manifest 无法解析：{exc}", file=sys.stderr)
        return 2
    report = evaluate(manifest, evidence_dir)
    if args.json_path:
        target = Path(args.json_path)
        if not target.is_absolute():
            target = ROOT / target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PRODUCTION_READY={str(report['production_ready']).upper()} "
          f"verdict={report['verdict']}")
    for check in report["checks"]:
        print(f"  {check['id']}: {check['status']} {check['reason']}".rstrip())
    for blocker in report["blockers"]:
        print(f"  BLOCKER: {blocker}")
    if report["failed"]:
        return 1
    if args.require_production_ready and not report["production_ready"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
