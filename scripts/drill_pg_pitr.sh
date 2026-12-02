#!/usr/bin/env bash
# PostgreSQL 16 WAL 持续归档 + 时间点恢复（PITR）隔离演练。
#
# 该脚本不触碰现有数据库：在临时目录 initdb 一个独立集群，开启 archive_mode，
# 做 base backup，写入两个可区分的时间点标记，然后恢复到中间时间点并校验：
#   before_base 必须存在（base backup 内）
#   after_base  必须存在（归档 WAL 重放）
#   after_target 必须不存在（恢复目标之后的数据不得出现）
#
# 用法：
#   bash scripts/drill_pg_pitr.sh
#   PITR_KEEP=1 PITR_WORK_DIR=/tmp/opencode/pitr-drill bash scripts/drill_pg_pitr.sh
#
# 依赖：PostgreSQL 16 的 initdb/pg_ctl/psql/pg_basebackup。找不到时用 PG_BIN 指定。
# 输出：默认写入 docs/evidence/v1.5.4/pitr_local.json；同时打印摘要。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PG_BIN="${PG_BIN:-/usr/lib/postgresql/16/bin}"
if [ ! -x "$PG_BIN/initdb" ]; then
  echo "找不到 PostgreSQL 16 二进制：$PG_BIN（用 PG_BIN 指定）" >&2
  exit 2
fi
export PATH="$PG_BIN:$PATH"
# 支持解包式 PostgreSQL（非系统安装）: 库文件通常位于 <prefix>/lib 或 <prefix>/lib/x86_64-linux-gnu。
PG_LIB_ROOT="$(cd "$PG_BIN/../../.." && pwd)"
for libdir in "$PG_LIB_ROOT/x86_64-linux-gnu" "$PG_LIB_ROOT"; do
  if [ -d "$libdir" ]; then
    export LD_LIBRARY_PATH="$libdir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  fi
done

WORK="${PITR_WORK_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/zhuxu-pitr.XXXXXX")}"
SRC="$WORK/source"
BASE="$WORK/base"
TARGET="$WORK/target"
ARCHIVE="$WORK/archive"
SOCK="$WORK/sock"
SOURCE_PORT="${PITR_SOURCE_PORT:-55440}"
TARGET_PORT="${PITR_TARGET_PORT:-55441}"
EVIDENCE="${PITR_EVIDENCE:-$ROOT/docs/evidence/v1.5.4/pitr_local.json}"
KEEP="${PITR_KEEP:-0}"
mkdir -p "$ARCHIVE" "$SOCK" "$(dirname "$EVIDENCE")"
chmod 700 "$WORK"

log() { printf '%s\n' "==> $*"; }
psql_src() { psql -X -v ON_ERROR_STOP=1 -h 127.0.0.1 -p "$SOURCE_PORT" -U postgres -d postgres "$@"; }
psql_tgt() { psql -X -v ON_ERROR_STOP=1 -h 127.0.0.1 -p "$TARGET_PORT" -U postgres -d postgres "$@"; }

cleanup() {
  local code=$?
  set +e
  [ -d "$SRC" ] && pg_ctl -D "$SRC" -m immediate stop >/dev/null 2>&1
  [ -d "$TARGET" ] && pg_ctl -D "$TARGET" -m immediate stop >/dev/null 2>&1
  if [ "$KEEP" != "1" ] && [ "$code" = "0" ]; then rm -rf "$WORK"; fi
  if [ "$KEEP" = "1" ]; then echo "保留演练目录：$WORK"; fi
  exit "$code"
}
trap cleanup EXIT

log "[1/9] 初始化隔离源集群（端口 $SOURCE_PORT）"
initdb -D "$SRC" -U postgres --auth=trust --no-locale -E UTF8 >/dev/null
cat >> "$SRC/postgresql.conf" <<EOF
listen_addresses = '127.0.0.1'
port = $SOURCE_PORT
unix_socket_directories = '$SOCK'
max_connections = 30
wal_level = replica
archive_mode = on
archive_timeout = 5
archive_command = 'test ! -f $ARCHIVE/%f && cp %p $ARCHIVE/%f'
EOF
pg_ctl -D "$SRC" -l "$WORK/source.log" -w start >/dev/null

log "[2/9] 建立演练库并写入 base backup 前数据"
psql_src -c "CREATE DATABASE pitr_demo;" >/dev/null
psql_src -d pitr_demo -c "
  CREATE TABLE pitr_probe (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    marker text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
  );" >/dev/null
psql_src -d pitr_demo -c "INSERT INTO pitr_probe(marker) VALUES ('before_base');" >/dev/null
before_base_count=$(psql_src -d pitr_demo -tAc "SELECT count(*) FROM pitr_probe WHERE marker='before_base';")

log "[3/9] pg_basebackup（在线基础备份）"
base_start=$(date +%s)
pg_basebackup -D "$BASE" -Fp -Xs -P -h 127.0.0.1 -p "$SOURCE_PORT" -U postgres >/dev/null
base_seconds=$(( $(date +%s) - base_start ))
test -f "$BASE/PG_VERSION" || { echo "base backup 缺少 PG_VERSION"; exit 1; }

log "[4/9] 写入恢复目标前数据并记录目标时间"
psql_src -d pitr_demo -c "INSERT INTO pitr_probe(marker) VALUES ('after_base');" >/dev/null
sleep 2
recovery_target=$(psql_src -d postgres -tAc "SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US') || '+00';")
sleep 2
psql_src -d pitr_demo -c "INSERT INTO pitr_probe(marker) VALUES ('after_target');" >/dev/null
psql_src -d pitr_demo -c "SELECT pg_switch_wal();" >/dev/null
psql_src -d postgres -c "SELECT pg_switch_wal();" >/dev/null

log "[5/9] 等待 WAL 归档完成"
for _ in $(seq 1 60); do
  archived=$(psql_src -d postgres -tAc "SELECT archived_count FROM pg_stat_archiver;" | tr -d '[:space:]')
  pending=$(psql_src -d postgres -tAc "SELECT count(*) FROM pg_ls_archive_statusdir() WHERE name LIKE '%.ready';" | tr -d '[:space:]')
  [ "${archived:-0}" -ge 1 ] && [ "${pending:-1}" = "0" ] && break
  sleep 1
done
test -n "${archived:-}" && test "${archived:-0}" -ge 1 || { echo "WAL 未归档"; exit 1; }
log "archived_count=$archived pending_ready=$pending"

log "[6/9] 停止源集群，准备恢复到 $recovery_target"
pg_ctl -D "$SRC" -m fast -w stop >/dev/null

log "[7/9] 从 base backup 恢复并配置 recovery target"
cp -a "$BASE" "$TARGET"
chmod 700 "$TARGET"
cat >> "$TARGET/postgresql.auto.conf" <<EOF
restore_command = 'cp $ARCHIVE/%f %p'
recovery_target_time = '$recovery_target'
recovery_target_action = 'promote'
recovery_target_inclusive = on
port = $TARGET_PORT
unix_socket_directories = '$SOCK'
archive_mode = off
EOF
touch "$TARGET/recovery.signal"

recovery_start=$(date +%s)
if ! pg_ctl -D "$TARGET" -l "$WORK/target.log" -w start >/dev/null; then
  echo "恢复启动失败，日志：$WORK/target.log" >&2
  tail -80 "$WORK/target.log" >&2 || true
  exit 1
fi
# pg_ctl -w 只保证能接受连接；目标时间点恢复期间仍可能处于 recovery。
# 必须等到 promote 完成、pg_is_in_recovery()=false，再做数据校验。
recovery_deadline=$(( $(date +%s) + 120 ))
while :; do
  in_recovery=$(psql_tgt -d postgres -tAc "SELECT pg_is_in_recovery();" 2>/dev/null | tr -d '[:space:]' || true)
  [ "$in_recovery" = "f" ] && break
  if [ "$(date +%s)" -ge "$recovery_deadline" ]; then
    echo "恢复在 120 秒内未完成 promote（pg_is_in_recovery=$in_recovery），日志：$WORK/target.log" >&2
    tail -80 "$WORK/target.log" >&2 || true
    exit 1
  fi
  sleep 1
done
recovery_seconds=$(( $(date +%s) - recovery_start ))

log "[8/9] 校验恢复结果"
in_recovery=$(psql_tgt -d postgres -tAc "SELECT pg_is_in_recovery();" | tr -d '[:space:]')
timeline=$(psql_tgt -d postgres -tAc "SELECT timeline_id FROM pg_control_checkpoint();" | tr -d '[:space:]')
before=$(psql_tgt -d pitr_demo -tAc "SELECT count(*) FROM pitr_probe WHERE marker='before_base';" | tr -d '[:space:]')
after_base=$(psql_tgt -d pitr_demo -tAc "SELECT count(*) FROM pitr_probe WHERE marker='after_base';" | tr -d '[:space:]')
after_target=$(psql_tgt -d pitr_demo -tAc "SELECT count(*) FROM pitr_probe WHERE marker='after_target';" | tr -d '[:space:]')
markers=$(psql_tgt -d pitr_demo -tAc "SELECT string_agg(marker, ',' ORDER BY id) FROM pitr_probe;")

fail=0
[ "$in_recovery" = "f" ] || { echo "目标库仍在恢复中"; fail=1; }
[ "$before" = "1" ] || { echo "before_base 缺失"; fail=1; }
[ "$after_base" = "1" ] || { echo "after_base 缺失（归档 WAL 未重放）"; fail=1; }
[ "$after_target" = "0" ] || { echo "after_target 被错误恢复（越过目标时间）"; fail=1; }
[ "$fail" = "0" ] || { echo "PITR 校验失败"; exit 1; }

log "[9/9] 输出 PITR 证据"
EVIDENCE="$EVIDENCE" WORK="$WORK" SOURCE_PORT="$SOURCE_PORT" TARGET_PORT="$TARGET_PORT" \
RECOVERY_TARGET="$recovery_target" ARCHIVED_COUNT="$archived" BASE_SECONDS="$base_seconds" \
RECOVERY_SECONDS="$recovery_seconds" TIMELINE="$timeline" BEFORE="$before" \
AFTER_BASE="$after_base" AFTER_TARGET="$after_target" MARKERS="$markers" \
BEFORE_BASE_COUNT="$before_base_count" python3 - <<'PY'
import json, os
from datetime import datetime, timezone
from pathlib import Path

data = {
    "status": "PASS",
    "scope": "local-isolated-postgresql-16",
    "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "recovery_target_time": os.environ["RECOVERY_TARGET"],
    "archived_wal_count": int(os.environ["ARCHIVED_COUNT"]),
    "base_backup_seconds": int(os.environ["BASE_SECONDS"]),
    "recovery_seconds": int(os.environ["RECOVERY_SECONDS"]),
    "timeline_after_promote": int(os.environ["TIMELINE"]),
    "rows": {
        "before_base": int(os.environ["BEFORE"]),
        "after_base": int(os.environ["AFTER_BASE"]),
        "after_target": int(os.environ["AFTER_TARGET"]),
    },
    "markers_after_recovery": os.environ["MARKERS"],
    "work_dir": os.environ["WORK"],
    "source_port": int(os.environ["SOURCE_PORT"]),
    "target_port": int(os.environ["TARGET_PORT"]),
    "rpo_note": "演练目标时间之后写入的 after_target 被正确丢弃；生产 RPO 取决于 archive_timeout/归档延迟。",
    "rto_note": "recovery_seconds 仅为本机隔离集群从启动恢复到可查询的耗时，不代表生产 RTO。",
}
Path(os.environ["EVIDENCE"]).write_text(
    json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(data, ensure_ascii=False, indent=2))
PY

echo "PG_PITR_OK target=$recovery_target archived=$archived recovery_seconds=$recovery_seconds markers=$markers"
