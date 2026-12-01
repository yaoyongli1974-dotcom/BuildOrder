#!/usr/bin/env bash
# PostgreSQL 16 备份 → 独立库恢复 → 数据一致性校验演练。
# 需要真实 PostgreSQL 16 与 pg_dump/pg_restore/psql；CI 中使用 postgres:16 服务容器。
set -euo pipefail

: "${PGHOST:=127.0.0.1}"
: "${PGPORT:=5432}"
: "${PGUSER:=postgres}"
: "${PGPASSWORD:=postgres}"
export PGHOST PGPORT PGUSER PGPASSWORD

# 优先使用 PostgreSQL 16 客户端：PG18 的 pg_dump 会输出服务端不认识的
# transaction_timeout 参数，导致恢复到 PG16 失败。
PG_BIN="${PG_BIN:-/usr/lib/postgresql/16/bin}"
if [ -x "${PG_BIN}/pg_dump" ]; then
  export PATH="${PG_BIN}:${PATH}"
fi

SOURCE_DB="${SOURCE_DB:-zhuxu_test}"
RESTORE_DB="${RESTORE_DB:-zhuxu_restore}"
BAD_DB="${BAD_DB:-zhuxu_restore_bad}"
DUMP="${DUMP:-/tmp/zhuxu-pg.dump}"
BAD_DUMP="${BAD_DUMP:-/tmp/zhuxu-pg-corrupt.dump}"
BACKEND_DIR="${BACKEND_DIR:-backend}"

export DATABASE_URL="postgresql+psycopg://${PGUSER}:${PGPASSWORD}@${PGHOST}:${PGPORT}/${SOURCE_DB}"

psql_admin() { psql -v ON_ERROR_STOP=1 -d postgres "$@"; }

recreate_db() {
  local db="$1"
  psql_admin -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='${db}' AND pid <> pg_backend_pid();" >/dev/null
  psql_admin -c "DROP DATABASE IF EXISTS ${db};" >/dev/null
  psql_admin -c "CREATE DATABASE ${db};" >/dev/null
}

echo "==> [1/6] 迁移到 head 并写入可校验的业务数据"
recreate_db "$SOURCE_DB"
(
  cd "$BACKEND_DIR"
  alembic upgrade head >/dev/null
  python - <<'PY'
from app.core.database import SessionLocal
from app.models.organization import OrganizationMember
from app.models.project import Project, ProjectMember
from app.models.template import Template
from app.models.user import Organization, User

with SessionLocal() as s:
    users = [
        User(email="drill-owner@example.com", username="drill_owner",
             hashed_password="x", role="system_admin"),
        User(email="drill-member@example.com", username="drill_member",
             hashed_password="x", role="user"),
    ]
    s.add_all(users)
    s.flush()
    org = Organization(name="恢复演练组织", code="DRILL-ORG", created_by=users[0].id)
    s.add(org)
    s.flush()
    s.add(OrganizationMember(organization_id=org.id, user_id=users[0].id,
                             role="owner", status="active"))
    s.add(OrganizationMember(organization_id=org.id, user_id=users[1].id,
                             role="member", status="active", invited_by=users[0].id))
    tpl = Template(template_code="DRILL-TPL", template_name="恢复演练模板",
                   created_by=users[0].id)
    s.add(tpl)
    s.flush()
    for i in range(3):
        p = Project(name=f"恢复演练工程 {i}", code=f"DRILL-P{i}",
                    owner_id=users[0].id, organization_id=org.id)
        s.add(p)
        s.flush()
        s.add(ProjectMember(project_id=p.id, user_id=users[0].id, role="owner"))
        s.add(ProjectMember(project_id=p.id, user_id=users[1].id, role="viewer",
                            added_by=users[0].id))
    s.commit()
print("seed-ok")
PY
)

echo "==> [2/6] pg_dump -Fc 备份"
start=$(date +%s)
pg_dump -Fc --no-owner --no-privileges -d "$SOURCE_DB" -f "$DUMP"
size=$(stat -c '%s' "$DUMP")
[ "$size" -gt 0 ] || { echo "备份文件为空"; exit 1; }
pg_restore -l "$DUMP" >/dev/null

echo "==> [3/6] 恢复到独立数据库（单事务）"
recreate_db "$RESTORE_DB"
pg_restore --single-transaction --no-owner --no-privileges -d "$RESTORE_DB" "$DUMP"
elapsed=$(( $(date +%s) - start ))

echo "==> [4/6] 校验记录数、关联与内容摘要"
fail=0
for t in users organizations organization_members projects project_members templates alembic_version; do
  a=$(psql -d "$SOURCE_DB" -tAc "SELECT count(*) FROM ${t};")
  b=$(psql -d "$RESTORE_DB" -tAc "SELECT count(*) FROM ${t};")
  echo "table=${t} source=${a} restore=${b}"
  [ "$a" = "$b" ] || fail=1
done
src_sum=$(psql -d "$SOURCE_DB" -tAc "SELECT md5(string_agg(code, ',' ORDER BY code)) FROM projects;")
dst_sum=$(psql -d "$RESTORE_DB" -tAc "SELECT md5(string_agg(code, ',' ORDER BY code)) FROM projects;")
echo "project_code_md5 source=${src_sum} restore=${dst_sum}"
[ "$src_sum" = "$dst_sum" ] || fail=1
orphans=$(psql -d "$RESTORE_DB" -tAc "SELECT count(*) FROM projects p LEFT JOIN organizations o ON o.id=p.organization_id WHERE p.organization_id IS NOT NULL AND o.id IS NULL;")
echo "orphan_project_org=${orphans}"
[ "$orphans" = "0" ] || fail=1
src_rev=$(psql -d "$SOURCE_DB" -tAc "SELECT version_num FROM alembic_version;")
dst_rev=$(psql -d "$RESTORE_DB" -tAc "SELECT version_num FROM alembic_version;")
echo "alembic_version source=${src_rev} restore=${dst_rev}"
[ "$src_rev" = "$dst_rev" ] || fail=1
[ "$fail" = "0" ] || { echo "恢复数据校验失败"; exit 1; }

echo "==> [5/6] 损坏备份必须无法恢复（fail-closed）"
head -c 512 "$DUMP" > "$BAD_DUMP"
recreate_db "$BAD_DB"
if pg_restore --single-transaction --no-owner --no-privileges -d "$BAD_DB" "$BAD_DUMP" >/tmp/bad-restore.log 2>&1; then
  echo "损坏备份被错误地恢复成功"; exit 1
fi
echo "corrupt_backup_rejected=ok"

echo "==> [6/6] 还原源库并输出演练证据"
psql_admin -c "DROP DATABASE IF EXISTS ${BAD_DB};" >/dev/null
psql -d "$RESTORE_DB" -c "SELECT count(*) AS projects FROM projects;" >/dev/null
echo "PG_DRILL_OK dump_bytes=${size} elapsed_seconds=${elapsed} restored_db=${RESTORE_DB}"
