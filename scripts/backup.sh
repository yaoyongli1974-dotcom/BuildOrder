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

mkdir -p "$BACKUP_ROOT"
# 并发备份互斥：同一时刻只允许一个备份进程，避免磁盘/带宽与清单竞争。
exec 9>"$BACKUP_ROOT/.backup.lock"
if ! flock -n 9; then
    echo "错误：已有备份任务正在运行（$BACKUP_ROOT/.backup.lock）" >&2
    exit 1
fi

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
# 先写入临时目录，全部成功后再原子重命名；中断不会留下“看似完整”的备份。
WORK="$BACKUP_ROOT/.partial-${TS}_${DB_MODE}${TAG:+_$TAG}-$$"
mkdir -p "$WORK"
trap 'rm -rf "$WORK"' EXIT

echo "开始备份：模式=$DB_MODE 目录=$DEST"

# 磁盘空间预检：数据库 + 上传目录按 2 倍估算，并预留 100MB。
# PostgreSQL 无法在不通客户端的情况下准确估算库大小，按 MIN_FREE_BYTES（默认 256MB）兜底。
UPLOAD_BYTES="$(du -sb "$UPLOAD_DIR_PATH" 2>/dev/null | cut -f1 || true)"
UPLOAD_BYTES="${UPLOAD_BYTES:-0}"
DB_BYTES=0
if [ "$DB_MODE" = "sqlite" ]; then
    DB_PATH_PRE="$(python3 "$HERE/_env.py" sqlite-path)"
    [ -f "$DB_PATH_PRE" ] && DB_BYTES="$(stat -c '%s' "$DB_PATH_PRE")"
fi
MIN_FREE_BYTES="${MIN_FREE_BYTES:-$((256 * 1024 * 1024))}"
NEED_BYTES=$((UPLOAD_BYTES * 2 + DB_BYTES + MIN_FREE_BYTES))
AVAIL_BYTES="$(df -PB1 "$BACKUP_ROOT" | awk 'NR==2 {print $4}')"
if [ "${AVAIL_BYTES:-0}" -lt "$NEED_BYTES" ]; then
    echo "错误：磁盘空间不足。需要约 $((NEED_BYTES / 1024 / 1024))MB，可用 $((AVAIL_BYTES / 1024 / 1024))MB" >&2
    exit 1
fi

if [ "$DB_MODE" = "sqlite" ]; then
    DB_PATH="$(python3 "$HERE/_env.py" sqlite-path)"
    if [ ! -f "$DB_PATH" ]; then
        echo "错误：SQLite 数据库文件不存在：$DB_PATH" >&2
        exit 1
    fi
    DB_FILE="database.sqlite"
    # sqlite3 在线备份 API 生成一致性快照，避免直接拷贝 WAL 活跃期文件。
    python3 - "$DB_PATH" "$WORK/$DB_FILE" <<'PY'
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
        --file="$WORK/$DB_FILE" "$PGDATABASE"
fi

if [ ! -s "$WORK/$DB_FILE" ]; then
    echo "错误：数据库备份文件为空，备份失败：$DEST/$DB_FILE" >&2
    exit 1
fi

mkdir -p "$UPLOAD_DIR_PATH"
tar -czf "$WORK/uploads.tar.gz" -C "$UPLOAD_DIR_PATH" .
if [ ! -s "$WORK/uploads.tar.gz" ]; then
    echo "错误：上传目录归档为空，备份失败" >&2
    exit 1
fi

python3 - "$WORK" "$DB_FILE" "$DATABASE_URL" "$UPLOAD_DIR_PATH" <<'PY'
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

mv "$WORK" "$DEST"
trap - EXIT

echo "备份完成：$DEST"
echo "文件：$(find "$DEST" -maxdepth 1 -type f -printf '%f ' | sort)"
