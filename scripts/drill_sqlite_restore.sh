#!/usr/bin/env bash
# SQLite 备份恢复真实演练：在隔离临时目录中执行 backup.sh → 篡改 → restore.sh → 校验。
# PostgreSQL 恢复演练需在具备 pg_dump/pg_restore 与真实数据库的验收环境执行（CI/生产演练），
# 不得以本脚本的 SQLite 结果替代 PostgreSQL 结论。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
TMP="$(mktemp -d /tmp/zhuxu-restore-drill.XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/scripts" "$TMP/backend/uploads"
cp "$HERE/backup.sh" "$HERE/backup_s3.sh" "$HERE/backup_verify.py" \
   "$HERE/restore.sh" "$HERE/_env.py" "$TMP/scripts/"
export DATABASE_URL="sqlite:///./drill.db"
export UPLOAD_DIR="./uploads"

python3 - "$TMP/backend/drill.db" <<'PY'
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
conn.execute("INSERT INTO projects VALUES ('p1', '演练工程-原始')")
conn.execute("CREATE TABLE attachments (id TEXT PRIMARY KEY, path TEXT NOT NULL)")
conn.execute("INSERT INTO attachments VALUES ('a1', 'uploads/evidence.pdf')")
conn.commit()
conn.close()
PY
printf '%%PDF-1.4\n%%drill\n' > "$TMP/backend/uploads/evidence.pdf"

echo "[1/4] 执行备份"
(cd "$TMP" && bash scripts/backup.sh >/dev/null)
MANIFEST="$(find "$TMP/backups" -maxdepth 2 -name manifest.txt | head -n1)"
test -n "$MANIFEST"

echo "[2/4] 篡改数据库与附件"
python3 - "$TMP/backend/drill.db" <<'PY'
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
conn.execute("UPDATE projects SET name='已被破坏' WHERE id='p1'")
conn.commit()
conn.close()
PY
echo "broken" > "$TMP/backend/uploads/evidence.pdf"

echo "[3/4] 执行恢复（FORCE=1）"
(cd "$TMP" && FORCE=1 bash scripts/restore.sh --latest >/dev/null)

echo "[4/4] 校验数据库与附件"
python3 - "$TMP/backend/drill.db" "$TMP/backend/uploads/evidence.pdf" <<'PY'
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
name = conn.execute("SELECT name FROM projects WHERE id='p1'").fetchone()[0]
count = conn.execute("SELECT count(*) FROM attachments").fetchone()[0]
conn.close()
assert integrity == "ok", integrity
assert name == "演练工程-原始", name
assert count == 1, count
with open(sys.argv[2], "rb") as fh:
    data = fh.read()
assert data.startswith(b"%PDF-"), data[:10]
print("SQLITE_RESTORE_DRILL=PASS", "integrity=ok", "rows=1", "attachment=ok")
PY
