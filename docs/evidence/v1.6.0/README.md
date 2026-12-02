# v1.6.0 证据索引

- 基线 Git SHA：`0a89acb2996eed67b544c9b1cfe1225e6ef34d3f`
- 采集环境：本地 Linux / Python 3.13.5 / Node 26.13.1 / SQLite
- 重要说明：本地证据采集于 v1.6.0 提交前工作树，**不能替代对应提交 SHA 的 CI 证据**；`production_readiness.py` 仍会因外部证据缺失阻断 `PRODUCTION READY`。可接受的生产证据必须来自干净 checkout 的同一 SHA CI Run。

## 1. 证据清单

| 文件 | 内容 | 结果 |
|---|---|---|
| `backend_sqlite_full.txt` | `pytest -q -rs` 全量后端回归 | 191 passed / 12 skipped（PG/Docker 条件项） |
| `frontend_unit_tests.txt` | Vitest 单元测试 | 18 文件/97 项通过 |
| `frontend_build_lint_typecheck.txt` | ESLint、tsc、Vite build | 通过（仅 chunk 体积警告） |
| `payment_sandbox_tests.txt` | 外部沙箱协议、验签、重放、退款未知状态 | 通过 |
| `financial_audit_tests.txt` | 财务审计单测 | 4 项通过 |
| `security_hardening_tests.txt` | 安全头、生产配置、既有安全回归 | 16 项通过 |
| `financial_audit_sample.json` | 独立审计 JSON（测试种子） | `PASS`，P0=0/P1=0 |
| `financial_audit_sample.csv` | 审计差异 CSV 样本 | 空差异 |
| `real_payment_not_verified.json` | 外部支付沙箱配置检查 | `NOT_VERIFIED` |
| `real_ai_not_verified.json` | 真实 AI 供应商配置检查 | `NOT_VERIFIED` |
| `postgres_dr_local_not_verified.json` | 本地 PG 能力检查 | `NOT_VERIFIED` |
| `migration_sqlite.txt` | SQLite upgrade/downgrade/upgrade/check | 全部 exit 0 |
| `version_consistency.json` | 后端/前端/lock/manifest/文档版本一致性 | `PASS` 1.6.0 |
| `ci_local_static_validation.txt` | CI YAML/needs 静态校验 | YAML_OK / NEEDS_OK |
| `security_bandit.txt` | Bandit 中高危扫描 | 0 medium/high |
| `security_pip_audit.txt` | Python 依赖漏洞 | 0 known |
| `security_npm_audit.txt` | 前端生产依赖漏洞 | 0 |
| `security_gitleaks.txt` | 密钥扫描 | `NOT_VERIFIED`（本地无二进制） |
| `production_readiness.json` / `.txt` | 生产准入评估 | `PRODUCTION_READY=FALSE` |

## 2. 复现命令

```bash
# 后端全量（串行执行，禁止与其他 pytest 共用 test_zhuxu.db）
cd backend
.venv/bin/python -m pytest -q -rs

# 支付沙箱 + v1.5.6 商业回归
.venv/bin/python -m pytest tests/test_v160_payment_sandbox.py tests/test_v156_commerce.py -q -rs

# 财务审计单测 + CLI 样本
.venv/bin/python -m pytest tests/test_v160_financial_audit.py -q
cd ..
backend/.venv/bin/python scripts/financial_audit.py \
  --json docs/evidence/v1.6.0/financial_audit_sample.json \
  --csv docs/evidence/v1.6.0/financial_audit_sample.csv --fail-on P0

# 安全回归
cd backend
.venv/bin/python -m pytest tests/test_v160_security_hardening.py \
  tests/test_security.py tests/test_auth_hardening.py -q -rs

# 前端
cd frontend
npm run lint
npm run typecheck
npm test
npm run build

# 外部证据（未配置时输出 NOT_VERIFIED，退出码 2）
cd ..
backend/.venv/bin/python scripts/verify_payment_sandbox.py --json docs/evidence/v1.6.0/real_payment.json
backend/.venv/bin/python scripts/verify_ai_provider.py --json docs/evidence/v1.6.0/real_ai.json

# PostgreSQL 灾备（需要 PG16 客户端与独立数据库）
bash scripts/drill_pg_restore.sh

# 生产准入（Tag/Release 加 --require-production-ready）
backend/.venv/bin/python scripts/production_readiness.py \
  --json docs/evidence/v1.6.0/production_readiness.json
```

## 3. 证据缺口

1. 对应干净 SHA 的 GitHub Actions CI Run 与 Release Gate artifact。
2. 真实支付 Sandbox 商户授权、下单/支付/回调/退款/退款回调原始回执。
3. 真实 AI 供应商 API Key、请求 ID、usage、账单与成本偏差报告。
4. PostgreSQL 16 独立库恢复、GPG 加密、RPO/RTO、损坏备份拒绝日志。
5. gitleaks、公网扫描、第三方渗透、生产容器 digest、GitHub Ruleset。

## 4. 禁止事项

- 不得把 SQLite 恢复结果当作 PostgreSQL 灾备证据。
- 不得把测试种子审计结果当作生产账务审计。
- 不得在缺少真实外部证据时把 `NOT_VERIFIED` 改为 `PASS`。
- 不得提交任何真实密钥、Token、密码、个人敏感数据或支付回执中的持卡人信息。
