#!/usr/bin/env bash
# 筑序恢复 v1.5：从 backups/<时间戳>_<模式>/ 恢复数据库、上传目录与（可选）S3 对象。
# 使用方式：
#   bash scripts/restore.sh backups/20261201_120000_sqlite   # 交互确认
#   FORCE=1 bash scripts/restore.sh --latest                 # 非交互（最新备份）
# 恢复前会校验备份完整性（SHA-256 + SQLite integrity_check / PG dump 目录）并再次备份当前数据；
# 恢复后调用 backup_verify.py 做对象清单与附件表对账，差异非零退出。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
BACKUP_ROOT="$ROOT/backups"

# 生产宿主机优先使用 backend/.venv（psycopg/boto3 与 API 依赖一致）；
# 仅当虚拟环境不存在时才回退系统 python3。
PYTHON_BIN="$ROOT/backend/.venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="$(command -v python3 || true)"
fi
if [ -z "$PYTHON_BIN" ]; then
    echo "错误：找不到 Python 解释器（需要 backend/.venv/bin/python 或 python3）" >&2
    exit 1
fi

# 与 backup.sh 保持同一套 .env / 环境变量解析风格。
eval "$("$PYTHON_BIN" - "$ROOT/.env" <<'PY'
import os, shlex, sys
from pathlib import Path

values = {"STORAGE_BACKEND": "local"}
path = Path(sys.argv[1])
if path.is_file():
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if key in values and len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key in values:
            values[key] = value
for key in values:
    if key in os.environ:
        values[key] = os.environ[key]
for key, value in values.items():
    print(f"{key}={shlex.quote(value)}")
PY
)"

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

eval "$("$PYTHON_BIN" "$HERE/_env.py" shell)"
CURRENT_MODE="$("$PYTHON_BIN" "$HERE/_env.py" db-mode)"
UPLOAD_DIR_PATH="$("$PYTHON_BIN" "$HERE/_env.py" upload-dir)"

echo "警告：此操作会用备份覆盖当前数据库与上传目录，正在运行的后端必须先停止，且不可撤销！"
echo "警告：备份源：$SOURCE"
echo "警告：当前数据库模式：$CURRENT_MODE（必须与备份模式一致）"

# 1) 备份自身完整性校验：manifest SHA-256 + 快照 integrity_check / dump 目录 + 对象归档。
#    校验脚本统一处理明文与 GPG 加密备份；校验失败立即拒绝恢复。
echo "正在校验备份完整性……"
if ! VERIFY_JSON="$("$PYTHON_BIN" "$HERE/backup_verify.py" "$SOURCE")"; then
    echo "错误：备份完整性校验失败，拒绝恢复" >&2
    exit 1
fi
printf '%s\n' "$VERIFY_JSON" | "$PYTHON_BIN" -c 'import json,sys; d=json.load(sys.stdin); print("校验结果：", d["overall"], {k: v["status"] for k, v in d["checks"].items()})'

DB_FILE_NAME="$(printf '%s\n' "$VERIFY_JSON" | "$PYTHON_BIN" -c 'import json,sys; print(json.load(sys.stdin)["manifest"].get("database_file", ""))')"
BACKUP_MODE="$(printf '%s\n' "$VERIFY_JSON" | "$PYTHON_BIN" -c 'import json,sys; print(json.load(sys.stdin)["manifest"].get("db_mode", ""))')"
if [ -z "$DB_FILE_NAME" ]; then
    echo "错误：备份清单缺少 database_file，拒绝恢复" >&2
    exit 1
fi
if [ -z "$BACKUP_MODE" ]; then
    case "$DB_FILE_NAME" in
        *.dump|*.dump.gpg) BACKUP_MODE="postgres" ;;
        *) BACKUP_MODE="sqlite" ;;
    esac
fi
if [ "$BACKUP_MODE" != "$CURRENT_MODE" ]; then
    echo "错误：备份模式（$BACKUP_MODE）与当前 DATABASE_URL 模式（$CURRENT_MODE）不一致，拒绝恢复" >&2
    exit 1
fi

# 加密备份先解密到受控临时目录（verify 已核对解密后的明文摘要）。
PLAIN_DIR="$(mktemp -d "$BACKUP_ROOT/.restore-plain.XXXXXX")"
trap 'rm -rf "$PLAIN_DIR"' EXIT
eval "$("$PYTHON_BIN" - "$SOURCE/manifest.txt" "$SOURCE" "$PLAIN_DIR" <<'PY'
import shlex, subprocess, sys
from pathlib import Path

manifest_path, root, plain_dir = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
manifest = {}
for line in manifest_path.read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.startswith("#"):
        key, value = line.split("=", 1)
        manifest[key] = value
paths = {}
for prefix in ("database", "uploads", "s3_objects", "objects_manifest"):
    name = manifest.get(f"{prefix}_file")
    if not name:
        continue
    src = root / name
    if name.endswith(".gpg"):
        plain_name = manifest.get(f"{prefix}_plain_file") or name[:-4]
        dest = plain_dir / Path(plain_name).name
        proc = subprocess.run(
            ["gpg", "--batch", "--yes", "--decrypt", "--output", str(dest), str(src)],
            capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit(f"解密失败：{name}（{proc.stderr.strip()[:200]}）")
        paths[prefix] = dest
    else:
        paths[prefix] = src
for prefix in ("database", "uploads", "s3_objects", "objects_manifest"):
    print(f"PLAIN_{prefix.upper()}={shlex.quote(str(paths.get(prefix, '')))}")
PY
)"

DB_SOURCE="${PLAIN_DATABASE:-}"
if [ -z "$DB_SOURCE" ] || [ ! -s "$DB_SOURCE" ]; then
    echo "错误：数据库备份文件为空或缺失，拒绝恢复：$DB_FILE_NAME" >&2
    exit 1
fi

UPLOADS_SOURCE="${PLAIN_UPLOADS:-}"
if [ -z "$UPLOADS_SOURCE" ] || [ ! -s "$UPLOADS_SOURCE" ]; then
    echo "警告：备份中缺少非空 uploads.tar.gz，将仅恢复数据库，不会改动上传目录" >&2
    UPLOADS_SOURCE=""
fi

S3_SOURCE="${PLAIN_S3_OBJECTS:-}"
S3_MANIFEST="${PLAIN_OBJECTS_MANIFEST:-}"
STORAGE_BACKEND_LOWER="${STORAGE_BACKEND:-local}"
if [ "$STORAGE_BACKEND_LOWER" = "s3" ]; then
    if [ -z "$S3_SOURCE" ] || [ ! -s "$S3_SOURCE" ] || [ -z "$S3_MANIFEST" ]; then
        echo "错误：当前 STORAGE_BACKEND=s3，但备份缺少 S3 对象归档或对象清单，拒绝恢复" >&2
        exit 1
    fi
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
    DB_PATH="$("$PYTHON_BIN" "$HERE/_env.py" sqlite-path)"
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
    eval "$("$PYTHON_BIN" "$HERE/_env.py" pg-shell)"
    PGPASSWORD="$PGPASSWORD" pg_restore --clean --if-exists --no-owner --no-privileges \
        --exit-on-error --host="$PGHOST" --port="$PGPORT" --username="$PGUSER" \
        --dbname="$PGDATABASE" "$DB_SOURCE"
    echo "数据库已恢复：$PGDATABASE"
fi

# 5) 恢复上传目录（S3 模式下 uploads 归档可能为空，按备份内容决定）
if [ -n "$UPLOADS_SOURCE" ]; then
    "$PYTHON_BIN" - "$UPLOAD_DIR_PATH" <<'PY'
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

# 6) STORAGE_BACKEND=s3：按对象清单中的原始 Key 逐对象写回，并回读校验。
if [ "$STORAGE_BACKEND_LOWER" = "s3" ]; then
    OBJ_TMP="$(mktemp -d "$BACKUP_ROOT/.restore-s3.XXXXXX")"
    tar -xzf "$S3_SOURCE" -C "$OBJ_TMP"
    PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON_BIN" - \
        "$ROOT/.env" "$OBJ_TMP/objects" "$S3_MANIFEST" <<'PY'
import hashlib, json, mimetypes, os, sys
from pathlib import Path

env_file, obj_root, manifest_file = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
if env_file.is_file():
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if not (key.startswith("S3_") or key == "STORAGE_BACKEND"):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)
os.environ["STORAGE_BACKEND"] = "s3"

import boto3  # noqa: E402
from app.core.config import settings  # noqa: E402

bucket = settings.S3_BUCKET
if not bucket:
    raise SystemExit("STORAGE_BACKEND=s3 必须配置 S3_BUCKET")
client = boto3.client(
    "s3", endpoint_url=settings.S3_ENDPOINT or None,
    aws_access_key_id=settings.S3_ACCESS_KEY or None,
    aws_secret_access_key=settings.S3_SECRET_KEY or None,
    region_name=settings.S3_REGION or None)
data = json.loads(manifest_file.read_text(encoding="utf-8"))
root = obj_root.resolve()
restored = 0
for item in data.get("objects", []):
    relative = item["relative_path"]
    if not relative or relative.startswith("/") or ".." in Path(relative).parts:
        raise SystemExit(f"非法对象键，拒绝恢复：{relative[:120]}")
    path = (root / relative).resolve()
    if not str(path).startswith(str(root) + "/"):
        raise SystemExit(f"对象键越界，拒绝恢复：{relative[:120]}")
    content = path.read_bytes()
    actual_sha = hashlib.sha256(content).hexdigest()
    if len(content) != item["size"] or actual_sha != item["sha256"]:
        raise SystemExit(f"归档对象与清单不符，拒绝恢复：{relative}")
    client.put_object(
        Bucket=bucket, Key=relative, Body=content,
        ContentType=mimetypes.guess_type(relative)[0] or "application/octet-stream",
        Metadata={"sha256": actual_sha})
    head = client.head_object(Bucket=bucket, Key=relative)
    if int(head["ContentLength"]) != item["size"] or \
            (head.get("Metadata") or {}).get("sha256") != actual_sha:
        raise SystemExit(f"S3 回读校验失败：{relative}")
    restored += 1
print(f"S3 对象已恢复并回读校验：{restored} 个（不删除备份中不存在的对象）")
PY
    rm -rf "$OBJ_TMP"
fi

# 7) 恢复后一致性对账：对象清单 vs document_attachments；差异非零退出。
echo "正在做恢复后一致性对账……"
set +e
RECON_JSON="$("$PYTHON_BIN" "$HERE/backup_verify.py" "$SOURCE" --db-url "$DATABASE_URL" --check-attachments 2>&1)"
RECON_RC=$?
set -e
printf '%s\n' "$RECON_JSON" | "$PYTHON_BIN" -c 'import json,sys; d=json.load(sys.stdin); print("对账结果：", d["checks"]["attachment_reconciliation"])' || true
if [ "$RECON_RC" -ne 0 ]; then
    echo "错误：恢复后一致性对账未通过（exit=$RECON_RC），请人工核查" >&2
    exit 1
fi

echo "恢复完成。请重启后端服务并抽查资料、附件与导出文件。"
