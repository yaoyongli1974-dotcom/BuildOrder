#!/usr/bin/env bash
# 筑序恢复：从 backups/<时间戳>_<模式>/ 恢复数据库与上传目录（SQLite / PostgreSQL）。
# 使用方式：
#   bash scripts/restore.sh backups/20261201_120000_sqlite   # 交互确认
#   FORCE=1 bash scripts/restore.sh --latest                 # 非交互（最新备份）
# 恢复前会自动再备份一次当前数据到 backups/，以便回滚。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
BACKUP_ROOT="$ROOT/backups"

if [ "${1:-}" = "--latest" ]; then
    SOURCE="$(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d ! -name '.*' -printf '%T@ %p\n' | sort -nr | head -n 1 | cut -d' ' -f2-)"
    if [ -z "$SOURCE" ]; then
        echo "错误：backups/ 下没有可恢复的备份目录" >&2
        exit 1
    fi
else
    SOURCE="${1:-}"
fi

if [ -z "$SOURCE" ] || [ ! -d "$SOURCE" ]; then
    echo "用法：bash scripts/restore.sh <备份目录|--latest>" >&2
    exit 2
fi
SOURCE="$(cd "$SOURCE" && pwd)"

eval "$(python3 "$HERE/_env.py" shell)"
CURRENT_MODE="$(python3 "$HERE/_env.py" db-mode)"
UPLOAD_DIR_PATH="$(python3 "$HERE/_env.py" upload-dir)"

echo "警告：此操作会用备份覆盖当前数据库与上传目录，正在运行的后端必须先停止，且不可撤销！"
echo "警告：备份源：$SOURCE"
echo "警告：当前数据库模式：$CURRENT_MODE（必须与备份模式一致）"

# 1) 校验备份文件存在且非空
DB_SOURCE=""
for candidate in "$SOURCE/database.sqlite" "$SOURCE/database.dump"; do
    if [ -e "$candidate" ]; then
        DB_SOURCE="$candidate"
        break
    fi
done
if [ -z "$DB_SOURCE" ]; then
    echo "错误：备份目录中没有 database.sqlite 或 database.dump" >&2
    exit 1
fi
if [ ! -s "$DB_SOURCE" ]; then
    echo "错误：数据库备份文件为空，拒绝恢复：$DB_SOURCE" >&2
    exit 1
fi

# 校验备份清单中的 SHA-256，拒绝被截断或篡改的备份。
if [ -f "$SOURCE/manifest.txt" ]; then
    python3 - "$SOURCE" <<'PY'
import hashlib, sys
from pathlib import Path
root = Path(sys.argv[1])
manifest = {}
for line in (root / "manifest.txt").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.startswith("#"):
        key, value = line.split("=", 1)
        manifest[key] = value
for name_key, hash_key in (("database_file", "database_sha256"), ("uploads_file", "uploads_sha256")):
    name = manifest.get(name_key)
    expected = manifest.get(hash_key)
    if not name or not expected:
        continue
    path = root / name
    if not path.exists():
        raise SystemExit(f"备份清单引用的文件不存在：{path}")
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    if h.hexdigest() != expected:
        raise SystemExit(f"备份文件校验失败（SHA-256 不匹配）：{path}")
print("备份清单 SHA-256 校验通过")
PY
else
    echo "警告：备份目录缺少 manifest.txt，无法校验完整性" >&2
fi

BACKUP_MODE="sqlite"
case "$(basename "$DB_SOURCE")" in
    database.dump) BACKUP_MODE="postgres" ;;
esac
if [ "$BACKUP_MODE" != "$CURRENT_MODE" ]; then
    echo "错误：备份模式（$BACKUP_MODE）与当前 DATABASE_URL 模式（$CURRENT_MODE）不一致，拒绝恢复" >&2
    exit 1
fi

UPLOADS_SOURCE="$SOURCE/uploads.tar.gz"
if [ ! -s "$UPLOADS_SOURCE" ]; then
    echo "警告：备份中缺少非空 uploads.tar.gz，将仅恢复数据库，不会改动上传目录" >&2
    UPLOADS_SOURCE=""
fi

# 2) 显式确认（FORCE=1 可跳过，用于自动化运维）
if [ "${FORCE:-0}" != "1" ]; then
    read -r -p "确认覆盖当前数据？请输入 yes 继续: " ANSWER
    if [ "$ANSWER" != "yes" ]; then
        echo "已取消恢复"
        exit 2
    fi
else
    echo "FORCE=1：已跳过交互确认（请确认你已停止后端服务）"
fi

# 3) 恢复前自动做一次安全备份
echo "正在为当前数据创建恢复前备份……"
bash "$HERE/backup.sh" pre-restore

# 4) 恢复数据库
if [ "$CURRENT_MODE" = "sqlite" ]; then
    DB_PATH="$(python3 "$HERE/_env.py" sqlite-path)"
    DB_DIR="$(dirname "$DB_PATH")"
    mkdir -p "$DB_DIR"
    cp "$DB_SOURCE" "$DB_PATH.restore.tmp"
    mv -f "$DB_PATH.restore.tmp" "$DB_PATH"
    # 旧 WAL/SHM 属于另一个数据库快照，必须清除
    rm -f "$DB_PATH-wal" "$DB_PATH-shm"
    echo "数据库已恢复：$DB_PATH"
else
    if ! command -v pg_restore >/dev/null 2>&1; then
        echo "错误：PostgreSQL 恢复需要 pg_restore（安装 postgresql-client）" >&2
        exit 1
    fi
    eval "$(python3 "$HERE/_env.py" pg-shell)"
    PGPASSWORD="$PGPASSWORD" pg_restore --clean --if-exists --no-owner --no-privileges \
        --exit-on-error --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
        --dbname="$PGDATABASE" "$DB_SOURCE"
    echo "数据库已恢复：$PGDATABASE"
fi

# 5) 恢复上传目录
if [ -n "$UPLOADS_SOURCE" ]; then
    python3 - "$UPLOAD_DIR_PATH" <<'PY'
import shutil, sys
from pathlib import Path
target = Path(sys.argv[1]).resolve()
if str(target) in ("/", str(Path.home())):
    raise SystemExit("拒绝清理危险目录：" + str(target))
target.mkdir(parents=True, exist_ok=True)
for child in target.iterdir():
    if child.is_dir() and not child.is_symlink():
        shutil.rmtree(child)
    else:
        child.unlink()
PY
    tar -xzf "$UPLOADS_SOURCE" -C "$UPLOAD_DIR_PATH"
    echo "上传目录已恢复：$UPLOAD_DIR_PATH"
else
    echo "上传目录未改动"
fi

echo "恢复完成。请重启后端服务并抽查资料、附件与导出文件。"
