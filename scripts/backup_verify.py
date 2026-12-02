#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""筑序 v1.5 备份校验与一致性对账（纯标准库，PG 对账可选 psycopg）。

检查项：
1. manifest.txt 记录的 SHA-256 与真实文件一致（加密备份解密后校验明文摘要）；
2. SQLite 快照 PRAGMA integrity_check；PostgreSQL custom dump 头 + pg_restore -l 目录；
3. S3 对象清单结构、对象归档内逐对象 SHA-256 / size；
4. 可选：对象清单与数据库 document_attachments 元数据对账（DATABASE_URL）。

输出 JSON 报告到 stdout；存在 FAIL 或不可验证的必检项时退出码 1（fail-closed）。

用法：
    python3 scripts/backup_verify.py backups/20261202_120000_sqlite
    python3 scripts/backup_verify.py <备份目录> --db-url sqlite:///./zhuxu.db --check-attachments
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASS, FAIL, SKIP, NOT_VERIFIED = "PASS", "FAIL", "SKIP", "NOT_VERIFIED"
FILE_PREFIXES = ("database", "uploads", "s3_objects", "objects_manifest")
MAX_SAMPLE = 20


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _samples(items: list[str]) -> list[str]:
    return items[:MAX_SAMPLE]


def parse_manifest(path: Path) -> tuple[dict[str, str], str | None]:
    if not path.is_file():
        return {}, f"备份清单不存在：{path}"
    manifest: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        manifest[key.strip()] = value.strip()
    return manifest, None


def materialize_files(root: Path, manifest: dict[str, str], tmp: Path) -> tuple[dict[str, Path], list[str]]:
    """返回 prefix -> 明文路径；加密文件用 gpg 解密到临时目录。"""
    paths: dict[str, Path] = {}
    errors: list[str] = []
    for prefix in FILE_PREFIXES:
        name = manifest.get(f"{prefix}_file")
        if not name:
            continue
        path = root / name
        if not path.is_file():
            errors.append(f"清单引用的文件不存在：{name}")
            continue
        if not name.endswith(".gpg"):
            paths[prefix] = path
            continue
        plain_name = manifest.get(f"{prefix}_plain_file") or name[:-4]
        plain = tmp / Path(plain_name).name
        if not shutil.which("gpg"):
            errors.append(f"文件 {name} 已加密但本机没有 gpg，无法校验明文摘要")
            continue
        proc = subprocess.run(
            ["gpg", "--batch", "--yes", "--decrypt", "--output", str(plain), str(path)],
            capture_output=True, text=True)
        if proc.returncode != 0 or not plain.is_file():
            errors.append(f"gpg 解密失败：{name}（{proc.stderr.strip()[:200]}）")
            continue
        paths[prefix] = plain
    return paths, errors


def check_file_hashes(manifest: dict[str, str], paths: dict[str, Path]) -> dict:
    files, errors = [], []
    for prefix in FILE_PREFIXES:
        expected = manifest.get(f"{prefix}_sha256")
        if not expected:
            continue  # local 模式没有 s3_objects / objects_manifest，属于正常跳过。
        path = paths.get(prefix)
        if path is None:
            errors.append(f"{prefix}: 无法取得待校验文件")
            continue
        actual = _digest(path)
        ok = actual == expected
        if not ok:
            errors.append(f"{prefix}: SHA-256 不匹配（清单 {expected[:12]}… / 实际 {actual[:12]}…）")
        size = manifest.get(f"{prefix}_size")
        if size is not None and str(path.stat().st_size) != size:
            errors.append(f"{prefix}: 文件大小不匹配（清单 {size} / 实际 {path.stat().st_size}）")
            ok = False
        files.append({"key": prefix, "file": path.name, "expected": expected,
                      "actual": actual, "status": PASS if ok else FAIL})
    return {"status": FAIL if errors else PASS, "files": files, "errors": errors}


def check_database(manifest: dict[str, str], paths: dict[str, Path]) -> dict:
    path = paths.get("database")
    if path is None:
        return {"status": FAIL, "detail": "无法取得数据库备份文件"}
    mode = manifest.get("db_mode") or ("sqlite" if path.suffix == ".sqlite" else "postgres")
    if mode == "sqlite":
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                row = conn.execute("PRAGMA integrity_check").fetchone()
            finally:
                conn.close()
        except sqlite3.Error as exc:
            return {"status": FAIL, "mode": mode, "detail": f"SQLite 打开失败：{exc}"}
        value = row[0] if row else ""
        return {"status": PASS if value == "ok" else FAIL, "mode": mode,
                "detail": f"PRAGMA integrity_check={value}"}
    if mode != "postgres":
        return {"status": FAIL, "mode": mode, "detail": f"未知数据库模式：{mode}"}
    try:
        header = path.open("rb").read(5)
    except OSError as exc:
        return {"status": FAIL, "mode": mode, "detail": f"读取 dump 失败：{exc}"}
    if header != b"PGDMP":
        return {"status": FAIL, "mode": mode, "detail": f"pg_dump custom format 头错误：{header!r}"}
    if not shutil.which("pg_restore"):
        return {"status": NOT_VERIFIED, "mode": mode,
                "detail": "PGDMP 头正确；缺少 pg_restore，pg_restore -l 目录校验未执行"}
    proc = subprocess.run(["pg_restore", "-l", str(path)],
                          capture_output=True, text=True)
    if proc.returncode != 0 or not proc.stdout.strip():
        return {"status": FAIL, "mode": mode,
                "detail": f"pg_restore -l 失败：{proc.stderr.strip()[:300]}"}
    return {"status": PASS, "mode": mode,
            "detail": f"pg_restore -l 成功（{len(proc.stdout.splitlines())} 行目录）"}


def check_objects(manifest: dict[str, str], paths: dict[str, Path]) -> dict:
    if "objects_manifest" not in paths:
        if manifest.get("storage_backend") == "s3":
            return {"status": FAIL, "detail": "storage_backend=s3 但备份缺少 objects_manifest.json"}
        return {"status": SKIP, "detail": "非 S3 备份，无对象清单"}
    try:
        data = json.loads(paths["objects_manifest"].read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"status": FAIL, "detail": f"对象清单解析失败：{exc}"}
    objects = data.get("objects")
    if not isinstance(objects, list):
        return {"status": FAIL, "detail": "对象清单缺少 objects 数组"}
    errors: list[str] = []
    seen: set[str] = set()
    expected: dict[str, dict] = {}
    for item in objects:
        if not isinstance(item, dict):
            errors.append("对象清单含非对象条目")
            continue
        rel = item.get("relative_path")
        if not isinstance(rel, str) or not rel or rel.startswith("/") or ".." in Path(rel).parts:
            errors.append(f"非法 relative_path：{str(rel)[:120]}")
            continue
        if rel in seen:
            errors.append(f"重复 relative_path：{rel}")
        seen.add(rel)
        if not isinstance(item.get("size"), int) or not isinstance(item.get("sha256"), str):
            errors.append(f"对象条目缺少 size/sha256：{rel}")
            continue
        expected[rel] = item

    archive = paths.get("s3_objects")
    if archive is None:
        return {"status": FAIL, "count": len(objects), "detail": "有对象清单但缺少 s3_objects.tar.gz"}
    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = [m for m in tar.getmembers() if m.isfile() and m.name.startswith("objects/")]
    except (OSError, tarfile.TarError) as exc:
        return {"status": FAIL, "count": len(objects), "detail": f"对象归档打开失败：{exc}"}
    archived: dict[str, tuple[int, str]] = {}
    for member in members:
        rel = member.name[len("objects/"):]
        with tarfile.open(archive, "r:gz") as tar:
            fh = tar.extractfile(member)
            if fh is None:
                errors.append(f"无法读取归档成员：{rel}")
                continue
            content = fh.read()
        archived[rel] = (len(content), hashlib.sha256(content).hexdigest())
    for rel, meta in expected.items():
        actual = archived.get(rel)
        if actual is None:
            errors.append(f"对象归档缺少：{rel}")
        elif actual[0] != meta["size"] or actual[1] != meta["sha256"]:
            errors.append(f"对象内容与清单不符：{rel}")
    for rel in archived:
        if rel not in expected:
            errors.append(f"归档含清单外对象：{rel}")
    return {"status": FAIL if errors else PASS, "count": len(objects),
            "archived": len(archived), "errors": _samples(errors)}


def _connect(db_url: str):
    if not db_url:
        return None, None, "未提供 DATABASE_URL"
    # .env 中的 DATABASE_URL 是 SQLAlchemy 形式（postgresql+psycopg://）；
    # psycopg/psycopg2 只接受原生 DSN，需去掉驱动后缀后再连接。
    if "://" in db_url:
        scheme, rest = db_url.split("://", 1)
        if scheme.startswith(("postgresql+", "postgres+")):
            db_url = scheme.split("+", 1)[0] + "://" + rest
    if db_url.startswith("sqlite"):
        raw = db_url.split("sqlite:///", 1)[1]
        path = Path(raw)
        if not path.is_absolute():
            path = (ROOT / "backend" / raw).resolve()
        if not path.is_file():
            return None, None, f"SQLite 数据库不存在：{path}"
        return "sqlite", sqlite3.connect(f"file:{path}?mode=ro", uri=True), None
    for module_name in ("psycopg", "psycopg2"):
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        try:
            return module_name, module.connect(db_url), None
        except Exception as exc:  # 凭据/网络错误：如实记为未验证
            return None, None, f"PostgreSQL 连接失败：{type(exc).__name__}"
    return None, None, "未安装 psycopg/psycopg2，无法连接 PostgreSQL"


def reconcile_attachments(manifest: dict[str, str], paths: dict[str, Path], db_url: str) -> dict:
    if "objects_manifest" not in paths:
        return {"status": SKIP, "detail": "备份无对象清单，无法对账"}
    try:
        data = json.loads(paths["objects_manifest"].read_text(encoding="utf-8"))
        backup = {item["relative_path"]: item
                  for item in data.get("objects", []) if isinstance(item, dict)
                  and isinstance(item.get("relative_path"), str)}
    except (OSError, ValueError, KeyError) as exc:
        return {"status": FAIL, "detail": f"对象清单解析失败：{exc}"}

    backend, conn, error = _connect(db_url)
    if conn is None:
        return {"status": NOT_VERIFIED, "detail": error or "无法连接数据库"}
    try:
        cur = conn.cursor()
        if backend == "sqlite":
            cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='document_attachments'")
        else:
            cur.execute("SELECT 1 FROM information_schema.tables WHERE table_name='document_attachments'")
        if cur.fetchone() is None:
            return {"status": SKIP, "detail": "数据库中无 document_attachments 表"}
        cur.execute("SELECT relative_path, size, checksum FROM document_attachments "
                    "WHERE storage_backend='s3'")
        rows = cur.fetchall()
    finally:
        conn.close()

    db_rows = {rel: {"size": size, "sha256": checksum} for rel, size, checksum in rows}
    missing_in_backup = sorted(set(db_rows) - set(backup))
    missing_in_db = sorted(set(backup) - set(db_rows))
    mismatch = []
    for rel in sorted(set(db_rows) & set(backup)):
        item = backup[rel]
        if item.get("size") != db_rows[rel]["size"] or item.get("sha256") != db_rows[rel]["sha256"]:
            mismatch.append(rel)
    problems = bool(missing_in_backup or missing_in_db or mismatch)
    return {
        "status": FAIL if problems else PASS,
        "db_backend": backend,
        "db_rows": len(db_rows),
        "backup_objects": len(backup),
        "missing_in_backup": _samples(missing_in_backup),
        "missing_in_db": _samples(missing_in_db),
        "mismatch": _samples(mismatch),
    }


def check_replica(source: Path, replica: Path) -> dict:
    """校验异地副本：清单一致 + 每个备份文件 size/SHA-256 一致。"""
    if not replica.is_dir():
        return {"status": FAIL, "detail": f"异地副本不存在：{replica}"}
    src_manifest, src_error = parse_manifest(source / "manifest.txt")
    dst_manifest, dst_error = parse_manifest(replica / "manifest.txt")
    if src_error or dst_error:
        return {"status": FAIL, "detail": src_error or dst_error}
    if src_manifest != dst_manifest:
        return {"status": FAIL, "detail": "异地副本 manifest.txt 内容不一致"}
    problems: list[str] = []
    checked = 0
    for prefix in FILE_PREFIXES:
        name = src_manifest.get(f"{prefix}_file")
        if not name:
            continue
        checked += 1
        a, b = source / name, replica / name
        if not b.is_file():
            problems.append(f"异地副本缺少文件：{name}")
            continue
        if a.stat().st_size != b.stat().st_size:
            problems.append(f"异地副本文件大小不一致：{name}")
            continue
        if _digest(a) != _digest(b):
            problems.append(f"异地副本文件 SHA-256 不一致：{name}")
    return {"status": FAIL if problems else PASS, "replica": str(replica),
            "files_checked": checked, "errors": _samples(problems)}


def main() -> int:
    parser = argparse.ArgumentParser(description="校验筑序备份完整性与对象一致性")
    parser.add_argument("backup_dir", help="备份目录（含 manifest.txt）")
    parser.add_argument("--db-url", default=os.environ.get("DATABASE_URL", ""),
                        help="对账用 DATABASE_URL；缺省读环境变量")
    parser.add_argument("--check-attachments", action="store_true",
                        help="对账对象清单与 document_attachments 元数据")
    parser.add_argument("--replica", default="",
                        help="异地副本目录；校验清单与逐文件 SHA-256")
    args = parser.parse_args()

    root = Path(args.backup_dir).resolve()
    report: dict = {"backup_dir": str(root), "checked_at": _now(),
                    "manifest": {}, "checks": {}, "overall": PASS, "errors": []}

    with tempfile.TemporaryDirectory(prefix="zhuxu-verify-") as tmp_name:
        tmp = Path(tmp_name)
        manifest, manifest_error = parse_manifest(root / "manifest.txt")
        # 完整回显清单，便于 restore.sh 直接取 database_file / *_plain_file 等字段。
        report["manifest"] = dict(manifest)
        if manifest_error:
            report["checks"]["manifest_hash"] = {"status": FAIL, "detail": manifest_error}
            report["errors"].append(manifest_error)
            report["checks"]["database_integrity"] = {"status": NOT_VERIFIED, "detail": "无清单"}
            report["overall"] = FAIL
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1

        paths, errors = materialize_files(root, manifest, tmp)
        for item in errors:
            report["errors"].append(item)
        hashes = check_file_hashes(manifest, paths)
        report["checks"]["manifest_hash"] = hashes
        report["errors"].extend(hashes["errors"])

        database = check_database(manifest, paths)
        report["checks"]["database_integrity"] = database
        if database["status"] == FAIL:
            report["errors"].append(f"数据库备份完整性：{database['detail']}")

        objects = check_objects(manifest, paths)
        report["checks"]["object_manifest"] = objects
        report["errors"].extend(objects.get("errors", []))

        if args.check_attachments:
            recon = reconcile_attachments(manifest, paths, args.db_url)
            report["checks"]["attachment_reconciliation"] = recon
        else:
            report["checks"]["attachment_reconciliation"] = {
                "status": SKIP, "detail": "未指定 --check-attachments"}

        if args.replica:
            report["checks"]["offsite_replica"] = check_replica(root, Path(args.replica).resolve())

    statuses = [c["status"] for c in report["checks"].values()]
    if FAIL in statuses:
        report["overall"] = FAIL
    elif NOT_VERIFIED in (hashes["status"], database["status"],
                          report["checks"]["attachment_reconciliation"]["status"]):
        report["overall"] = "INCOMPLETE"
    else:
        report["overall"] = PASS
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["overall"] in (FAIL, "INCOMPLETE") else 0


if __name__ == "__main__":
    sys.exit(main())
