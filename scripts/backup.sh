#!/usr/bin/env bash
# 筑序备份：真实备份数据库（SQLite / PostgreSQL）+ 上传目录到 backups/<时间戳>_<模式>/。
# 使用方式：bash scripts/backup.sh
# 可通过 .env 或环境变量 DATABASE_URL / UPLOAD_DIR 指定目标；不依赖第三方工具（PostgreSQL 需 pg_dump）。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
BACKUP_ROOT="$ROOT/backups"

eval "$(python3 "$HERE/_env.py" shell)"
DB_MODE="$(python3 "$HERE/_env.py" db-mode)"
UPLOAD_DIR_PATH="$(python3 "$HERE/_env.py" upload-dir)"

TS="$(date +%Y%m%d_%H%M%S)"
# 可选标签用于区分普通备份与恢复前的保护性备份，例如 backup.sh pre-restore
TAG="${1:-}"
DEST="$BACKUP_ROOT/${TS}_${DB_MODE}${TAG:+_$TAG}"
# 同一秒内重复执行不得覆盖已有备份（恢复前备份曾因目录重名覆盖恢复源）
n=2
while [ -e "$DEST" ]; do
    DEST="$BACKUP_ROOT/${TS}_${DB_MODE}${TAG:+_$TAG}_$n"
    n=$((n + 1))
done
mkdir -p "$DEST"

echo "开始备份：模式=$DB_MODE 目录=$DEST"

if [ "$DB_MODE" = "sqlite" ]; then
    DB_PATH="$(python3 "$HERE/_env.py" sqlite-path)"
    if [ ! -f "$DB_PATH" ]; then
        echo "错误：SQLite 数据库文件不存在：$DB_PATH" >&2
        exit 1
    fi
    DB_FILE="database.sqlite"
    # sqlite3 在线备份 API 生成一致性快照，避免直接拷贝 WAL 活跃期文件。
    python3 - "$DB_PATH" "$DEST/$DB_FILE" <<'PY'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
try:
    src.backup(dst)
finally:
    dst.close()
    src.close()
PY
else
    if ! command -v pg_dump >/dev/null 2>&1; then
        echo "错误：PostgreSQL 模式需要 pg_dump（安装 postgresql-client）" >&2
        exit 1
    fi
    eval "$(python3 "$HERE/_env.py" pg-shell)"
    DB_FILE="database.dump"
    PGPASSWORD="$PGPASSWORD" pg_dump --format=custom --no-owner --no-privileges \
        --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
        --file="$DEST/$DB_FILE" "$PGDATABASE"
fi

if [ ! -s "$DEST/$DB_FILE" ]; then
    echo "错误：数据库备份文件为空，备份失败：$DEST/$DB_FILE" >&2
    exit 1
fi

mkdir -p "$UPLOAD_DIR_PATH"
tar -czf "$DEST/uploads.tar.gz" -C "$UPLOAD_DIR_PATH" .
if [ ! -s "$DEST/uploads.tar.gz" ]; then
    echo "错误：上传目录归档为空，备份失败" >&2
    exit 1
fi

python3 - "$DEST" "$DB_FILE" "$DATABASE_URL" "$UPLOAD_DIR_PATH" <<'PY'
import hashlib, sys
from pathlib import Path
dest, db_file, url, uploads = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]

def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

db_path = dest / db_file
arc_path = dest / "uploads.tar.gz"
lines = [
    "# 筑序备份清单",
    f"created_at={__import__('datetime').datetime.now().isoformat(timespec='seconds')}",
    f"database_file={db_file}",
    f"database_size={db_path.stat().st_size}",
    f"database_sha256={digest(db_path)}",
    "uploads_file=uploads.tar.gz",
    f"uploads_size={arc_path.stat().st_size}",
    f"uploads_sha256={digest(arc_path)}",
    f"database_url_scheme={url.split('://', 1)[0]}",
    "note=SQLite 快照由 sqlite3.backup 生成；PostgreSQL 为 pg_dump custom format。恢复前请停止后端服务。",
]
(dest / "manifest.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
PY

echo "备份完成：$DEST"
echo "文件：$(find "$DEST" -maxdepth 1 -type f -printf '%f ' | sort)"
