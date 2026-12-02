#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.6.0 版本元数据一致性检查。

校验后端 API 版本、前端 package.json/package-lock、证据 manifest 与交付文档
版本一致。任何不一致都以非 0 退出，供 Release Gate 阻断。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_RE = re.compile(r'version="(\d+\.\d+\.\d+)"')
PACKAGE_VERSION_RE = re.compile(r'"version":\s*"(\d+\.\d+\.\d+)"')


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def collect() -> dict[str, object]:
    problems: list[str] = []
    manifest_path = ROOT / "docs" / "evidence" / "v1.6.0" / "manifest.json"
    manifest = _read_json(manifest_path)
    expected = str(manifest.get("version") or "").strip()
    if not expected:
        problems.append("manifest.json 缺少 version")

    main_text = (ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    api_versions = sorted(set(VERSION_RE.findall(main_text)))
    if api_versions != [expected]:
        problems.append(f"backend/app/main.py 版本 {api_versions} != {expected}")

    package = _read_json(ROOT / "frontend" / "package.json")
    package_version = str(package.get("version") or "")
    if package_version != expected:
        problems.append(f"frontend/package.json 版本 {package_version} != {expected}")

    lock_path = ROOT / "frontend" / "package-lock.json"
    if lock_path.exists():
        lock = _read_json(lock_path)
        lock_versions = {
            str((lock.get("packages") or {}).get("", {}).get("version") or ""),
            str(lock.get("version") or ""),
        }
        lock_versions.discard("")
        if lock_versions != {expected}:
            problems.append(f"frontend/package-lock.json 版本 {sorted(lock_versions)} != {expected}")

    docs = sorted(ROOT.glob(f"docs/v{expected}-*.md"))
    if not docs:
        problems.append(f"缺少 docs/v{expected}-*.md 交付文档")

    readme_path = ROOT / "README.md"
    readme_version = ""
    if readme_path.exists():
        first_line = readme_path.read_text(encoding="utf-8").splitlines()[0] if readme_path.stat().st_size else ""
        match = re.search(r"（v(\d+\.\d+\.\d+)）", first_line)
        if match:
            readme_version = match.group(1)
            if readme_version != expected:
                problems.append(f"README.md 标题版本 {readme_version} != {expected}")
        else:
            problems.append("README.md 标题缺少 (vX.Y.Z) 版本标记")

    return {
        "version": expected,
        "backend_api_versions": api_versions,
        "frontend_package_version": package_version,
        "readme_version": readme_version,
        "docs_count": len(docs),
        "status": "PASS" if not problems else "FAIL",
        "problems": problems,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    try:
        report = collect()
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        report = {"status": "FAIL", "problems": [f"{type(exc).__name__}: {exc}"]}
    print(f"VERSION_CONSISTENCY status={report['status']} version={report.get('version')}")
    for problem in report.get("problems", []):
        print(f"PROBLEM: {problem}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
