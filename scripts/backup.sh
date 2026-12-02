#!/usr/bin/env bash
# 筑序备份 v1.5：真实备份数据库（SQLite / PostgreSQL）+ 上传目录 + （可选）S3 对象到 backups/<时间戳>_<模式>/。
# 使用方式：bash scripts/backup.sh [标签]
# 可通过 .env 或环境变量 DATABASE_URL / UPLOAD_DIR / BACKUP_RETENTION_DAYS / GPG_RECIPIENT /
# BACKUP_STATUS_FILE / STORAGE_BACKEND 指定目标；不依赖第三方工具（PostgreSQL 需 pg_dump，
# 完整性目录校验需 pg_restore，S3 导出需 backend/.venv 中的 boto3）。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
BACKUP_ROOT="$ROOT/backups"

eval "$(python3 "$HERE/_env.py" shell)"
DB_MODE="$(python3 "$HERE/_env.py" db-mode)"
UPLOAD_DIR_PATH="$(python3 "$HERE/_env.py" upload-dir)"

# v1.5 新增参数沿用 _env.py 的 .env 解析风格（不修改 _env.py 的既有接口）。
eval "$(python3 - "$ROOT/.env" <<'PY'
import os, shlex, sys
from pathlib import Path

DEFAULTS = {
    "BACKUP_RETENTION_DAYS": "14",
    "BACKUP_STATUS_FILE": "",
    "BACKUP_STALE_HOURS": "26",
    "GPG_RECIPIENT": "",
    "STORAGE_BACKEND": "local",
    "BACKUP_OFFSITE_DIR": "",
    "BACKUP_OFFSITE_REQUIRED": "false",
}
values = dict(DEFAULTS)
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

mkdir -p "$BACKUP_ROOT"
# 状态文件：默认 backups/backup_status.json；相对路径按仓库根解析（告警侧建议使用绝对路径）。
case "$BACKUP_STATUS_FILE" in
    /*) STATUS_FILE="$BACKUP_STATUS_FILE" ;;
    *)  STATUS_FILE="$ROOT/${BACKUP_STATUS_FILE:-backups/backup_status.json}" ;;
esac

STARTED_AT="$(python3 -c 'from datetime import datetime, timezone; print(datetime.now(timezone.utc).isoformat(timespec="seconds"))')"
FINAL_STATUS=failed
SKIP_FAIL_STATUS=0
WORK=""

# 原子写入备份状态文件，保留 last_success_at / last_failure_at 供告警评估。
backup_write_status() {
    local status="$1" message="${2:-}"
    BACKUP_STATUS_VALUE="$status" BACKUP_STATUS_MESSAGE="$message" \
    BACKUP_STATUS_PATH="$STATUS_FILE" BACKUP_STATUS_STARTED="$STARTED_AT" \
    BACKUP_STATUS_MODE="$DB_MODE" BACKUP_STATUS_DEST="${DEST:-}" \
    BACKUP_STATUS_META="${STATUS_META:-}" \
    python3 - <<'PY' || true
import json, os
from datetime import datetime, timezone
from pathlib import Path

path = Path(os.environ["BACKUP_STATUS_PATH"])
status = os.environ["BACKUP_STATUS_VALUE"]
now = datetime.now(timezone.utc).isoformat(timespec="seconds")
data = {}
try:
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(loaded, dict):
        data = loaded
except (OSError, ValueError):
    pass
data["status"] = status
data["started_at"] = os.environ["BACKUP_STATUS_STARTED"]
data["db_mode"] = os.environ["BACKUP_STATUS_MODE"]
data["schema_version"] = 1
if os.environ.get("BACKUP_STATUS_DEST"):
    data["destination"] = os.environ["BACKUP_STATUS_DEST"]
if status == "success":
    data["finished_at"] = now
    data["last_success_at"] = now
    data["last_error"] = ""
elif status == "failed":
    data["finished_at"] = now
    data["last_failure_at"] = now
    data["last_error"] = os.environ.get("BACKUP_STATUS_MESSAGE", "")[:1000]
else:
    data["finished_at"] = ""
meta = os.environ.get("BACKUP_STATUS_META")
if meta:
    try:
        data.update(json.loads(meta))
    except ValueError:
        pass
path.parent.mkdir(parents=True, exist_ok=True)
tmp = path.with_suffix(path.suffix + ".tmp")
tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
os.replace(tmp, path)
PY
}

backup_write_status running

# 并发备份互斥：同一时刻只允许一个备份进程，避免磁盘/带宽与清单竞争。
exec 9>"$BACKUP_ROOT/.backup.lock"
if ! flock -n 9; then
    BACKUP_STATUS_MESSAGE="已有备份任务正在运行" backup_write_status failed "已有备份任务正在运行"
    SKIP_FAIL_STATUS=1
    echo "错误：已有备份任务正在运行（$BACKUP_ROOT/.backup.lock）" >&2
    exit 1
fi

backup_on_exit() {
    code=$?
    trap - EXIT
    if [ "$FINAL_STATUS" != "success" ] && [ "$SKIP_FAIL_STATUS" != "1" ]; then
        backup_write_status failed "备份异常退出（exit=$code）"
    fi
    if [ -n "$WORK" ]; then
        rm -rf "$WORK"
    fi
    return "$code"
}
trap backup_on_exit EXIT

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

echo "开始备份：模式=$DB_MODE 目录=$DEST 状态文件=$STATUS_FILE"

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

INTEGRITY_LINE=""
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
    # 备份完整性自校验：在临时目录内对快照做 PRAGMA integrity_check。
    python3 - "$WORK/$DB_FILE" <<'PY'
import sqlite3, sys
conn = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
try:
    row = conn.execute("PRAGMA integrity_check").fetchone()
finally:
    conn.close()
if not row or row[0] != "ok":
    raise SystemExit(f"备份快照 SQLite integrity_check 失败：{row}")
PY
    INTEGRITY_LINE="database_integrity=ok"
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
    # 备份完整性自校验：pg_restore -l 能读出目录即证明 custom dump 未截断。
    # 缺 pg_restore 时不伪造 PASS，显式记为 skipped_no_pg_restore 并由 backup_verify.py 标为未验证。
    if command -v pg_restore >/dev/null 2>&1; then
        PGPASSWORD="$PGPASSWORD" pg_restore -l "$WORK/$DB_FILE" >/dev/null
        INTEGRITY_LINE="database_dump_list=ok"
    else
        echo "警告：缺少 pg_restore，无法执行 pg_restore -l 目录校验（备份仍会记录 SHA-256）" >&2
        INTEGRITY_LINE="database_dump_list=skipped_no_pg_restore"
    fi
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

# S3 对象备份：真实遍历 bucket 导出对象并生成含 relative_path/size/sha256 的清单。
STORAGE_BACKEND_LOWER="${STORAGE_BACKEND:-local}"
if [ "$STORAGE_BACKEND_LOWER" = "s3" ]; then
    echo "正在导出 S3 对象……"
    bash "$HERE/backup_s3.sh" "$WORK/s3_export" "$ROOT/.env"
    cp "$WORK/s3_export/objects_manifest.json" "$WORK/objects_manifest.json"
    tar -czf "$WORK/s3_objects.tar.gz" -C "$WORK/s3_export" objects
    rm -rf "$WORK/s3_export"
fi

# 生成清单：记录起止时间 / DB 模式 / 完整性校验结果；可选 GPG 加密后删除明文。
python3 - "$WORK" "$DB_FILE" "$DATABASE_URL" "$UPLOAD_DIR_PATH" "$DB_MODE" \
    "$STARTED_AT" "$INTEGRITY_LINE" "$STORAGE_BACKEND_LOWER" "${GPG_RECIPIENT:-}" <<'PY'
import hashlib, json, os, shutil, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

(dest_raw, db_file, url, uploads, db_mode, started, integrity_line,
 storage_backend, recipient) = sys.argv[1:10]
dest = Path(dest_raw)


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


if recipient:
    if not shutil.which("gpg"):
        raise SystemExit("已配置 GPG_RECIPIENT，但本机没有 gpg")
    probe = subprocess.run(["gpg", "--batch", "--list-keys", recipient],
                           capture_output=True, text=True)
    if probe.returncode != 0:
        raise SystemExit(f"GPG_RECIPIENT 对应的公钥不可用：{recipient}")

manifest = {
    "#": "筑序备份清单 v1.5",
    "format_version": "1",
    "started_at": started,
    "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "db_mode": db_mode,
    "database_plain_file": db_file,
    "database_file": db_file,
    "database_size": str((dest / db_file).stat().st_size),
    "database_sha256": digest(dest / db_file),
    "uploads_plain_file": "uploads.tar.gz",
    "uploads_file": "uploads.tar.gz",
    "uploads_size": str((dest / "uploads.tar.gz").stat().st_size),
    "uploads_sha256": digest(dest / "uploads.tar.gz"),
    "storage_backend": storage_backend,
    "database_url_scheme": url.split("://", 1)[0],
    "note": ("SQLite 快照由 sqlite3.backup 生成；PostgreSQL 为 pg_dump custom format。"
             "恢复前请停止后端服务。加密备份的 SHA-256 记录的是明文摘要。"),
}
if integrity_line and "=" in integrity_line:
    key, value = integrity_line.split("=", 1)
    manifest[key] = value

if storage_backend == "s3":
    for key, name in (("s3_objects", "s3_objects.tar.gz"),
                      ("objects_manifest", "objects_manifest.json")):
        path = dest / name
        if not path.is_file():
            raise SystemExit(f"S3 备份缺少 {name}")
        manifest[f"{key}_plain_file"] = name
        manifest[f"{key}_file"] = name
        manifest[f"{key}_size"] = str(path.stat().st_size)
        manifest[f"{key}_sha256"] = digest(path)

if recipient:
    manifest["encryption"] = "gpg"
    manifest["gpg_recipient"] = recipient
    for prefix in ("database", "uploads", "s3_objects", "objects_manifest"):
        plain_name = manifest.get(f"{prefix}_plain_file")
        if not plain_name:
            continue
        plain = dest / plain_name
        cipher = plain.with_name(plain.name + ".gpg")
        subprocess.run([
            "gpg", "--batch", "--yes", "--trust-model", "always", "--encrypt",
            "--recipient", recipient, "--output", str(cipher), str(plain),
        ], check=True)
        if not cipher.is_file() or cipher.stat().st_size == 0:
            raise SystemExit(f"GPG 加密产物为空：{cipher}")
        manifest[f"{prefix}_file"] = cipher.name
        manifest[f"{prefix}_cipher_size"] = str(cipher.stat().st_size)
        manifest[f"{prefix}_cipher_sha256"] = digest(cipher)
        plain.unlink()  # 只保留密文，明文摘要仍可用于解密后校验。

lines = ["# 筑序备份清单 v1.5"]
for key, value in manifest.items():
    if key != "#":
        lines.append(f"{key}={value}")
(dest / "manifest.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
PY

mv "$WORK" "$DEST"

# v1.5.2 异地副本：复制到独立目录/NAS/对象存储挂载点，并逐文件校验 SHA-256。
# 未配置时明确记为 not_configured，不能把“本地备份成功”当成异地副本已建立。
OFFSITE_META='{"offsite_status":"not_configured"}'
if [ -n "${BACKUP_OFFSITE_DIR:-}" ]; then
    OFFSITE_DEST="$BACKUP_OFFSITE_DIR/$(basename "$DEST")"
    OFFSITE_TMP="$OFFSITE_DEST.partial-$$"
    rm -rf "$OFFSITE_TMP"
    if mkdir -p "$BACKUP_OFFSITE_DIR" 2>/dev/null \
        && cp -a "$DEST" "$OFFSITE_TMP" 2>/dev/null \
        && mv "$OFFSITE_TMP" "$OFFSITE_DEST" 2>/dev/null \
        && python3 - "$DEST" "$OFFSITE_DEST" <<'PY'
import hashlib, sys
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
if not (dst / "manifest.txt").is_file():
    raise SystemExit("异地副本缺少 manifest.txt")
if hashlib.sha256((src / "manifest.txt").read_bytes()).digest() != \
        hashlib.sha256((dst / "manifest.txt").read_bytes()).digest():
    raise SystemExit("异地副本 manifest.txt 不一致")
for line in (src / "manifest.txt").read_text(encoding="utf-8").splitlines():
    if "=" not in line or line.startswith("#"):
        continue
    key, name = line.split("=", 1)
    if not key.endswith("_file"):
        continue
    a, b = src / name, dst / name
    if not b.is_file() or a.stat().st_size != b.stat().st_size:
        raise SystemExit(f"异地副本文件缺失或大小不一致：{name}")
    if hashlib.sha256(a.read_bytes()).digest() != hashlib.sha256(b.read_bytes()).digest():
        raise SystemExit(f"异地副本文件 SHA-256 不一致：{name}")
PY
    then
        OFFSITE_META="$(python3 - "$OFFSITE_DEST" <<'PY'
import json, sys
print(json.dumps({"offsite_status": "replicated", "offsite_destination": sys.argv[1]},
                 ensure_ascii=False))
PY
)"
    else
        rm -rf "$OFFSITE_TMP"
        OFFSITE_META="$(python3 - "$BACKUP_OFFSITE_DIR" <<'PY'
import json, sys
print(json.dumps({"offsite_status": "failed", "offsite_destination": sys.argv[1]},
                 ensure_ascii=False))
PY
)"
        if [ "${BACKUP_OFFSITE_REQUIRED:-false}" = "true" ]; then
            backup_write_status failed "异地副本复制或校验失败（BACKUP_OFFSITE_REQUIRED=true）"
            SKIP_FAIL_STATUS=1
            echo "错误：异地副本失败且要求强制成功，终止备份" >&2
            exit 1
        fi
        echo "警告：异地副本复制或校验失败（未要求强制成功）" >&2
    fi
fi

# 保留策略：按目录名中的创建时间清理超过 BACKUP_RETENTION_DAYS 的备份（永不删除本次备份）。
STATUS_META="$(python3 - "$BACKUP_ROOT" "$BACKUP_RETENTION_DAYS" "$DEST" <<'PY'
import json, re, shutil, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

root, raw_days, keep = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
result = {"retention_days": raw_days, "retention_deleted": [], "retention_errors": []}
try:
    days = int(raw_days)
    if days < 0:
        raise ValueError("负数")
except ValueError:
    result["retention_errors"].append(f"非法 BACKUP_RETENTION_DAYS={raw_days!r}")
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0)
cutoff = datetime.now(timezone.utc) - timedelta(days=days)
keep = keep.resolve()
try:
    children = list(root.iterdir())
except OSError as exc:
    result["retention_errors"].append(str(exc))
    children = []
for child in children:
    if not child.is_dir() or child.name.startswith(".") or child.resolve() == keep:
        continue
    match = re.match(r"^(\d{8})_(\d{6})_(sqlite|postgres)", child.name)
    if not match:
        continue
    try:
        created = datetime.strptime(match.group(1) + match.group(2),
                                    "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        continue
    if created >= cutoff:
        continue
    try:
        shutil.rmtree(child)
        result["retention_deleted"].append(child.name)
    except OSError as exc:
        result["retention_errors"].append(f"{child.name}: {exc}")
print(json.dumps(result, ensure_ascii=False))
PY
)"

# 合并异地副本结果到状态文件，供告警与发布证据读取。
STATUS_META="$(python3 - "${STATUS_META:-}" "$OFFSITE_META" <<'PY'
import json, sys
merged = {}
for raw in sys.argv[1:]:
    try:
        merged.update(json.loads(raw))
    except ValueError:
        pass
print(json.dumps(merged, ensure_ascii=False))
PY
)"

backup_write_status success
FINAL_STATUS=success

echo "备份完成：$DEST"
echo "文件：$(find "$DEST" -maxdepth 1 -type f -printf '%f ' | sort)"
if [ -n "${STATUS_META:-}" ]; then
    echo "保留策略/异地副本：$STATUS_META"
fi
