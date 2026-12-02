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
EVIDENCE_DIR="${EVIDENCE_DIR:-docs/evidence/v1.6.0}"
BACKUP_ENCRYPTION_REQUIRED="${BACKUP_ENCRYPTION_REQUIRED:-false}"
BACKUP_GPG_RECIPIENT="${BACKUP_GPG_RECIPIENT:-}"
SEED_STAMP="${SEED_STAMP:-/tmp/zhuxu-drill-seed-epoch}"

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
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.database import SessionLocal
from app.models.ai_billing import AiBudget, AiCall, AiPriceVersion
from app.models.commerce import CommerceLedger, Order, OrderItem, Payment, Refund
from app.models.organization import OrganizationMember
from app.models.product import Plan, Subscription, SubscriptionEvent
from app.models.project import Project, ProjectMember
from app.models.template import Template
from app.models.user import Organization, User

now = datetime.now(timezone.utc).replace(tzinfo=None)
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

    plan = Plan(code="DRILL-PLAN", name="恢复演练套餐", price_cents=9900,
                currency="CNY", billing_period="month", features={"ai": True})
    s.add(plan)
    s.flush()
    order = Order(order_no="DRILL-ORDER-1", user_id=users[0].id,
                  organization_id=org.id, plan_code=plan.code, status="paid",
                  currency="CNY", subtotal_cents=9900, discount_cents=0,
                  total_cents=9900, quantity=1, idempotency_key="drill-order-1",
                  provider="external-sandbox", paid_at=now,
                  detail={"merchant_order_no": "DRILL-ORDER-1"})
    s.add(order)
    s.flush()
    s.add(OrderItem(order_id=order.id, plan_code=plan.code, plan_name=plan.name,
                    quantity=1, unit_price_cents=9900, amount_cents=9900,
                    billing_period="month"))
    payment = Payment(payment_no="DRILL-PAY-1", order_id=order.id,
                      provider="external-sandbox",
                      provider_payment_no="SANDBOX-PAY-1", status="partially_refunded",
                      amount_cents=9900, currency="CNY", refunded_cents=1000,
                      idempotency_key="drill-pay-1", paid_at=now, attempt_count=1,
                      detail={"merchant_order_no": "DRILL-ORDER-1",
                              "provider_amount_cents": 9900, "provider_currency": "CNY"})
    s.add(payment)
    s.flush()
    refund = Refund(refund_no="DRILL-REFUND-1", payment_id=payment.id,
                    order_id=order.id, amount_cents=1000, currency="CNY",
                    status="succeeded", reason="drill partial refund",
                    provider="external-sandbox",
                    provider_refund_no="SANDBOX-REFUND-1",
                    idempotency_key="drill-refund-1", requested_by=users[0].id,
                    processed_at=now, detail={"reason": "drill"})
    s.add(refund)
    s.flush()
    s.add_all([
        CommerceLedger(entry_type="payment_succeeded",
                       idempotency_key=f"payment_succeeded:{payment.id}",
                       direction="in", amount_cents=9900, currency="CNY",
                       order_id=order.id, payment_id=payment.id, actor_id=users[0].id),
        CommerceLedger(entry_type="refund_succeeded",
                       idempotency_key=f"refund_succeeded:{refund.id}",
                       direction="out", amount_cents=1000, currency="CNY",
                       order_id=order.id, payment_id=payment.id, refund_id=refund.id,
                       actor_id=users[0].id),
    ])
    sub = Subscription(organization_id=org.id, plan_code=plan.code, status="active",
                       period_start=now, period_end=now + timedelta(days=30),
                       created_by=users[0].id)
    s.add(sub)
    s.flush()
    s.add(SubscriptionEvent(subscription_id=sub.id, event="payment_activated",
                            from_status="trialing", to_status="active",
                            plan_code=plan.code, actor_id=users[0].id,
                            detail={"payment_no": payment.payment_no}))
    price = AiPriceVersion(provider="http-model", model="drill-model",
                           version="drill-2026-12", currency="CNY",
                           input_price_micros_per_1k=30000,
                           output_price_micros_per_1k=60000,
                           effective_at=now, is_active=True, created_by=users[0].id)
    s.add(price)
    s.flush()
    cost = (1000 * 30000) // 1000 + (500 * 60000) // 1000
    s.add(AiCall(request_id="drill-ai-1", idempotency_key="drill-ai-1",
                 user_id=users[0].id, organization_id=org.id, provider="http-model",
                 model="drill-model", provider_request_id="provider-req-1",
                 status="succeeded", input_tokens=1000, output_tokens=500,
                 total_tokens=1500, provider_usage={"prompt_tokens": 1000,
                 "completion_tokens": 500, "total_tokens": 1500},
                 billable_input_tokens=1000, billable_output_tokens=500,
                 price_version_id=price.id,
                 price_snapshot={"price_version_id": price.id, "version": price.version,
                                 "input_price_micros_per_1k": 30000,
                                 "output_price_micros_per_1k": 60000,
                                 "currency": "CNY"},
                 currency="CNY", estimated_cost_micros=cost,
                 actual_cost_micros=cost, billed_cost_micros=cost,
                 billing_status="settled", result_summary={"estimated_input_tokens": 1000},
                 completed_at=now))
    s.add(AiBudget(scope_type="global", scope_id="", period="daily",
                   period_start=now.strftime("%Y-%m-%d"),
                   limit_micros=5_000_000_000, used_micros=cost,
                   reserved_micros=0, currency="CNY"))
    s.commit()
Path(os.environ.get("SEED_STAMP", "/tmp/zhuxu-drill-seed-epoch")).write_text(
    str(int(datetime.now(timezone.utc).timestamp())), encoding="utf-8")
print("seed-ok")
PY
)

echo "==> [2/6] pg_dump -Fc 备份、校验和与可选加密"
seed_epoch=$(cat "$SEED_STAMP")
dump_start=$(date +%s)
pg_dump -Fc --no-owner --no-privileges -d "$SOURCE_DB" -f "$DUMP"
size=$(stat -c '%s' "$DUMP")
[ "$size" -gt 0 ] || { echo "备份文件为空"; exit 1; }
pg_restore -l "$DUMP" >/dev/null

dump_sha=$(sha256sum "$DUMP" | awk '{print $1}')
restore_artifact="$DUMP"
encrypted=false
if [ -n "$BACKUP_GPG_RECIPIENT" ]; then
  command -v gpg >/dev/null || { echo "要求加密但 gpg 不可用"; exit 1; }
  gpg --batch --yes --trust-model always -e -r "$BACKUP_GPG_RECIPIENT" \
      -o "${DUMP}.gpg" "$DUMP"
  gpg --batch --yes -d -o "${DUMP}.decrypted" "${DUMP}.gpg"
  [ "$(sha256sum "${DUMP}.decrypted" | awk '{print $1}')" = "$dump_sha" ] \
    || { echo "解密后校验和不一致"; exit 1; }
  pg_restore -l "${DUMP}.decrypted" >/dev/null
  restore_artifact="${DUMP}.decrypted"
  encrypted=true
  rm -f "$DUMP"
  echo "backup_encryption=gpg verified=true"
elif [ "$BACKUP_ENCRYPTION_REQUIRED" = "true" ]; then
  echo "BACKUP_ENCRYPTION_REQUIRED=true 但未配置 BACKUP_GPG_RECIPIENT"; exit 1
else
  echo "backup_encryption=not_configured (本地演练允许；生产门禁需显式加密证据)"
fi

echo "==> [3/6] 恢复到独立数据库（单事务）"
recreate_db "$RESTORE_DB"
restore_start=$(date +%s)
pg_restore --single-transaction --no-owner --no-privileges -d "$RESTORE_DB" "$restore_artifact"
restore_end=$(date +%s)
elapsed=$(( restore_end - dump_start ))
rto_seconds=$(( restore_end - restore_start ))
rpo_seconds=$(( dump_start - seed_epoch ))

echo "==> [4/6] 校验记录数、关联、账务一致性与迁移版本"
fail=0
TABLES="users organizations organization_members projects project_members templates orders order_items payments refunds commerce_ledger subscriptions subscription_events ai_price_versions ai_calls ai_budgets alembic_version"
for t in $TABLES; do
  a=$(psql -d "$SOURCE_DB" -tAc "SELECT count(*) FROM ${t};")
  b=$(psql -d "$RESTORE_DB" -tAc "SELECT count(*) FROM ${t};")
  echo "table=${t} source=${a} restore=${b}"
  [ "$a" = "$b" ] || fail=1
done
for expr in \
  "SELECT md5(string_agg(code, ',' ORDER BY code)) FROM projects" \
  "SELECT md5(string_agg(order_no || ':' || total_cents || ':' || status, ',' ORDER BY order_no)) FROM orders" \
  "SELECT md5(string_agg(payment_no || ':' || amount_cents || ':' || refunded_cents || ':' || status, ',' ORDER BY payment_no)) FROM payments" \
  "SELECT md5(string_agg(refund_no || ':' || amount_cents || ':' || status, ',' ORDER BY refund_no)) FROM refunds" \
  "SELECT md5(string_agg(idempotency_key || ':' || direction || ':' || amount_cents, ',' ORDER BY idempotency_key)) FROM commerce_ledger"; do
  a=$(psql -d "$SOURCE_DB" -tAc "$expr;")
  b=$(psql -d "$RESTORE_DB" -tAc "$expr;")
  echo "content_md5 source=${a} restore=${b}"
  [ "$a" = "$b" ] || fail=1
done

check_sql() {
  local label="$1" sql="$2" expected="${3:-0}"
  local got
  got=$(psql -d "$RESTORE_DB" -tAc "$sql;")
  echo "financial_check=${label} value=${got} expected=${expected}"
  [ "$got" = "$expected" ] || fail=1
}

check_sql "orphan_project_org" "SELECT count(*) FROM projects p LEFT JOIN organizations o ON o.id=p.organization_id WHERE p.organization_id IS NOT NULL AND o.id IS NULL"
check_sql "order_total_mismatch" "SELECT count(*) FROM orders WHERE total_cents <> subtotal_cents - discount_cents"
check_sql "payment_order_amount_mismatch" "SELECT count(*) FROM payments p JOIN orders o ON o.id=p.order_id WHERE p.amount_cents <> o.total_cents OR upper(p.currency) <> upper(o.currency)"
check_sql "payment_refunded_mismatch" "SELECT count(*) FROM payments p WHERE p.refunded_cents <> COALESCE((SELECT SUM(r.amount_cents) FROM refunds r WHERE r.payment_id=p.id AND r.status='succeeded'),0)"
check_sql "refund_over_payment" "SELECT count(*) FROM refunds r JOIN payments p ON p.id=r.payment_id WHERE r.amount_cents > p.amount_cents"
check_sql "payment_ledger_missing" "SELECT count(*) FROM payments p WHERE p.status IN ('succeeded','refunded','partially_refunded') AND NOT EXISTS (SELECT 1 FROM commerce_ledger l WHERE l.idempotency_key='payment_succeeded:'||p.id)"
check_sql "refund_ledger_missing" "SELECT count(*) FROM refunds r WHERE r.status='succeeded' AND NOT EXISTS (SELECT 1 FROM commerce_ledger l WHERE l.idempotency_key='refund_succeeded:'||r.id)"
check_sql "ledger_orphan_payment" "SELECT count(*) FROM commerce_ledger l WHERE l.payment_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM payments p WHERE p.id=l.payment_id)"
check_sql "ledger_duplicate_idempotency" "SELECT count(*) FROM (SELECT idempotency_key FROM commerce_ledger WHERE idempotency_key IS NOT NULL GROUP BY idempotency_key HAVING count(*)>1) d"
check_sql "ai_settled_cost_mismatch" "SELECT count(*) FROM ai_calls c WHERE c.billing_status='settled' AND c.billed_cost_micros <> ((c.billable_input_tokens * COALESCE((c.price_snapshot->>'input_price_micros_per_1k')::bigint,0))/1000 + (c.billable_output_tokens * COALESCE((c.price_snapshot->>'output_price_micros_per_1k')::bigint,0))/1000)"
check_sql "ai_released_but_billed" "SELECT count(*) FROM ai_calls WHERE billing_status IN ('released','unknown') AND billed_cost_micros <> 0"
check_sql "ai_budget_overrun" "SELECT count(*) FROM ai_budgets WHERE used_micros + reserved_micros > limit_micros"
check_sql "subscription_missing_for_paid_org_order" "SELECT count(*) FROM orders o WHERE o.status='paid' AND o.organization_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM subscriptions s WHERE s.organization_id=o.organization_id)"

src_rev=$(psql -d "$SOURCE_DB" -tAc "SELECT version_num FROM alembic_version;")
dst_rev=$(psql -d "$RESTORE_DB" -tAc "SELECT version_num FROM alembic_version;")
echo "alembic_version source=${src_rev} restore=${dst_rev}"
[ "$src_rev" = "$dst_rev" ] || fail=1
[ "$fail" = "0" ] || { echo "恢复数据校验失败"; exit 1; }

echo "==> [5/6] 损坏备份必须无法恢复（fail-closed）"
head -c 512 "$restore_artifact" > "$BAD_DUMP"
recreate_db "$BAD_DB"
if pg_restore --single-transaction --no-owner --no-privileges -d "$BAD_DB" "$BAD_DUMP" >/tmp/bad-restore.log 2>&1; then
  echo "损坏备份被错误地恢复成功"; exit 1
fi
echo "corrupt_backup_rejected=ok"

echo "==> [6/6] 还原源库并输出演练证据"
psql_admin -c "DROP DATABASE IF EXISTS ${BAD_DB};" >/dev/null
psql -d "$RESTORE_DB" -c "SELECT count(*) AS projects FROM projects;" >/dev/null
mkdir -p "$EVIDENCE_DIR"
GIT_SHA="$(git -C "$(dirname "$0")/.." rev-parse HEAD 2>/dev/null || true)" \
DUMP_BYTES="$size" DUMP_SHA="$dump_sha" ENCRYPTED="$encrypted" \
RPO="$rpo_seconds" RTO="$rto_seconds" ELAPSED="$elapsed" \
SOURCE_DB="$SOURCE_DB" RESTORE_DB="$RESTORE_DB" EVIDENCE_DIR="$EVIDENCE_DIR" \
python - <<'PY'
import json
import os
from datetime import datetime, timezone
from pathlib import Path

report = {
    "status": "PASS",
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "git_sha": os.environ.get("GIT_SHA", ""),
    "engine": "PostgreSQL 16",
    "source_db": os.environ.get("SOURCE_DB", ""),
    "restore_db": os.environ.get("RESTORE_DB", ""),
    "dump_bytes": int(os.environ.get("DUMP_BYTES", "0")),
    "dump_sha256": os.environ.get("DUMP_SHA", ""),
    "encrypted": os.environ.get("ENCRYPTED", "false") == "true",
    "restore_method": "pg_restore --single-transaction into independent database",
    "rpo_seconds": int(os.environ.get("RPO", "0")),
    "rto_seconds": int(os.environ.get("RTO", "0")),
    "total_elapsed_seconds": int(os.environ.get("ELAPSED", "0")),
    "checks": {
        "table_counts": "PASS",
        "content_checksums": "PASS",
        "financial_invariants": "PASS",
        "corrupt_backup_rejected": "PASS",
        "alembic_version": "PASS",
    },
    "notes": "RPO=seed commit 到 pg_dump 开始；RTO=独立库 pg_restore 开始到结束。",
}
path = Path(os.environ.get("EVIDENCE_DIR", "docs/evidence/v1.6.0")) / "pg_restore_drill.json"
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"PG_DRILL_EVIDENCE {path}")
PY
echo "PG_DRILL_OK dump_bytes=${size} elapsed_seconds=${elapsed} rpo_seconds=${rpo_seconds} rto_seconds=${rto_seconds} encrypted=${encrypted} restored_db=${RESTORE_DB}"
