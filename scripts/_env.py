#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""backup.sh / restore.sh 共用的环境变量解析助手（纯标准库）。

.env 中可能出现含空格或中文的值（如 PROJECT_NAME），因此不能用 bash source；
本脚本只提取备份恢复所需的键，并用 shlex.quote 输出可安全 eval 的赋值。

用法：
    eval "$(python3 scripts/_env.py shell)"     # DATABASE_URL / UPLOAD_DIR
    python3 scripts/_env.py db-mode             # sqlite 或 postgres
    python3 scripts/_env.py sqlite-path         # SQLite 数据库绝对路径
    python3 scripts/_env.py upload-dir          # 上传目录绝对路径
    eval "$(python3 scripts/_env.py pg-shell)"  # PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE
"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
DEFAULTS = {
    "DATABASE_URL": "sqlite:///./zhuxu.db",
    "UPLOAD_DIR": "./uploads",
}
KEYS = tuple(DEFAULTS)


def load_env() -> dict[str, str]:
    values = dict(DEFAULTS)
    if ENV_FILE.exists():
        for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key in values:
                values[key] = value
    for key in KEYS:
        if key in os.environ:
            values[key] = os.environ[key]
    return values


def backend_path(rel: str) -> Path:
    path = Path(rel).expanduser()
    return path if path.is_absolute() else (ROOT / "backend" / path).resolve()


def sqlite_path(url: str) -> Path:
    if "sqlite:///" not in url:
        raise SystemExit("DATABASE_URL 不是 SQLite 连接串")
    raw = url.split("sqlite:///", 1)[1]
    return backend_path(raw)


def db_mode(url: str) -> str:
    if url.startswith("sqlite"):
        return "sqlite"
    if url.startswith("postgres"):
        return "postgres"
    raise SystemExit(f"不支持的 DATABASE_URL: {url!r}（仅支持 SQLite / PostgreSQL）")


def pg_parts(url: str) -> dict[str, str]:
    parsed = urlsplit(url)
    return {
        "PGHOST": unquote(parsed.hostname or "localhost"),
        "PGPORT": str(parsed.port or 5432),
        "PGUSER": unquote(parsed.username or "postgres"),
        "PGPASSWORD": unquote(parsed.password or ""),
        "PGDATABASE": unquote((parsed.path or "/postgres").lstrip("/").split("?", 1)[0]),
    }


def emit(assignments: dict[str, str]) -> None:
    for key, value in assignments.items():
        print(f"{key}={shlex.quote(value)}")


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("用法: _env.py <shell|db-mode|sqlite-path|upload-dir|pg-shell>")
    mode = sys.argv[1]
    env = load_env()
    url = env["DATABASE_URL"]
    if mode == "shell":
        emit(env)
    elif mode == "db-mode":
        print(db_mode(url))
    elif mode == "sqlite-path":
        print(sqlite_path(url))
    elif mode == "upload-dir":
        print(backend_path(env["UPLOAD_DIR"]))
    elif mode == "pg-shell":
        emit(pg_parts(url))
    else:
        raise SystemExit(f"未知模式: {mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
