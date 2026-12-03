# 02 · v1.6.0 技术资产盘点与保护清单

> 目的：确认哪些能力是**真实存在且可复用**的底座，避免 v2.0 重复开发或降级安全。判定标准：代码路径真实存在 + 有对应测试文件 + 能用一句话说清其边界。**“代码存在”不等于“外部环境已验证”**，后者单列。

## 2.1 资产分级口径

| 状态 | 含义 |
|---|---|
| **VERIFIED-IN-REPO** | 代码存在，且有对应自动化测试覆盖（测试可能未在最新主线通过，见 01.6） |
| **PRESENT** | 代码存在，测试覆盖薄弱或无对应测试 |
| **NOT_VERIFIED** | 依赖外部环境（真实商户、真实模型账单、独立 PG、公网），本轮未取得证据 |
| **BROKEN** | 代码存在但最新主线 CI 失败，或逻辑上无法满足其声明 |

## 2.2 支付与商业化

| 能力 | 代码路径 | 状态 |
|---|---|---|
| 支付适配器协议 | `backend/app/services/payment_adapters.py::PaymentProvider` | VERIFIED-IN-REPO（`tests/test_v160_payment_sandbox.py`） |
| HMAC 时间戳验签 | `HmacSignedProvider.sign/verify_signature`、`ExternalSandboxProvider.sign_with_timestamp` | VERIFIED-IN-REPO |
| 重放窗口保护 | `ExternalSandboxProvider.verify_signature` 中时间戳容差校验 | VERIFIED-IN-REPO |
| external-sandbox HTTP 适配器 | `ExternalSandboxProvider.create_payment/refund`（httpx，超时/5xx 分类） | VERIFIED-IN-REPO（契约测试，非真实商户） |
| 5xx/超时 → `unknown` | `ExternalSandboxProvider` 异常分类 + `commerce_service._mark_refund_unknown` | VERIFIED-IN-REPO |
| 金额/币种校验 | `commerce_service.initiate_payment`、`request_refund`、`_check_refund_amount` | VERIFIED-IN-REPO |
| 回调幂等 | `PaymentWebhookEvent` + `handle_webhook` 唯一约束/状态机 | VERIFIED-IN-REPO |
| checkout 敏感字段过滤 | `backend/app/schemas/commerce.py` + `api/commerce.py` 响应模型 | VERIFIED-IN-REPO |
| 订单/支付/退款/订阅 | `commerce_service.py`（`create_order`/`initiate_payment`/`handle_webhook`/`request_refund`/`_settle_refund`/`_settle_late_refunds`） | VERIFIED-IN-REPO（`tests/test_v15_commerce.py`、`test_v156_commerce.py`） |
| 真实支付沙箱交易 | — | **NOT_VERIFIED**（无 API Key/商户授权） |

关键边界：`sandbox_payments_allowed()` 在 production 环境禁止 sandbox 与 external-sandbox，属 fail-closed 设计，v2.0 不得放宽。

## 2.3 生产安全

| 能力 | 代码路径 | 状态 |
|---|---|---|
| 安全响应头 | `core/middleware.py::SecurityHeadersMiddleware` | VERIFIED-IN-REPO（`tests/test_v160_security_hardening.py`） |
| 生产关闭 docs/redoc/openapi | `main.py` 中 `_docs_enabled` | VERIFIED-IN-REPO |
| 生产配置校验 / fail-closed | `core/config.py` + 安全测试 | VERIFIED-IN-REPO |
| 限流、请求上下文、可观测性 | `RateLimitMiddleware`、`RequestContextMiddleware`、`ObservabilityMiddleware` | VERIFIED-IN-REPO |
| 依赖与静态扫描 | CI `security` job（pip-audit/bandit/npm audit/gitleaks） | CI 该 Job 通过 |
| 公网安全扫描、GitHub Ruleset 证据 | — | **NOT_VERIFIED** |

## 2.4 财务审计

| 能力 | 代码路径 | 状态 |
|---|---|---|
| 只读审计引擎 | `services/financial_audit.py::run_financial_audit` | VERIFIED-IN-REPO（`test_v160_financial_audit.py`） |
| JSON/CSV 输出 | `write_json`/`write_csv`，CLI `scripts/financial_audit.py` | **BROKEN in CI**：`no such table: orders`（审计 CLI 在未迁移库上运行） |
| 账务不变量（支付/退款/流水/订阅/AI 计费/预算） | `run_financial_audit` 内 Finding 规则 | VERIFIED-IN-REPO（样本数据） |
| 生产真实账务审计 | — | **NOT_VERIFIED** |

## 2.5 AI 供应商与计费

| 能力 | 代码路径 | 状态 |
|---|---|---|
| 本地规则 provider | `ai_model_adapters.py::LocalRulesProvider` | VERIFIED-IN-REPO（`test_v15_ai.py`） |
| HTTP provider（超时/熔断/限流/重试分类） | `HttpModelProvider`、`_CircuitBreaker`、`_RateLimiter` | VERIFIED-IN-REPO |
| usage/request_id | `AiCall` 模型 + `ai_service._run_provider` | VERIFIED-IN-REPO（`test_v156_ai_billing.py`） |
| 成本核算与预算 | `ai_billing_service.reserve_call/settle_success/release_call/mark_unknown`、`AiPriceVersion`、`AiBudget` | VERIFIED-IN-REPO |
| 重复 request_id 不重复计费 | `AiSuggestion.ai_call_id` + `_existing_suggestions` | VERIFIED-IN-REPO |
| 真实供应商账单核对 | `验证脚本` | **NOT_VERIFIED** |

## 2.6 灾备与发布治理

| 能力 | 代码路径 | 状态 |
|---|---|---|
| PG 恢复演练脚本 | `scripts/`（CI `disaster-recovery-tests`、`backup-restore-postgres`） | CI 通过（CI 环境 PG16） |
| 备份校验和 / 篡改拒绝 | 灾备脚本 + `test_v15_dr.py` | VERIFIED-IN-REPO |
| 可选 GPG | 灾备脚本 | PRESENT |
| RPO/RTO 证据 | `docs/evidence/v1.6.0/postgres_dr_local_not_verified.json` | **NOT_VERIFIED**（声明本地无 PG/Docker） |
| 18 个必要 Job 的 Release Gate | `.github/workflows/ci.yml` release-gate `EXPECTED_JOBS`（实为 18 个） | **BROKEN**：依赖 Job 失败 → gate 失败 |
| 版本一致性校验 | `production-readiness` job 内版本步骤 | 通过（但不覆盖 README 标题） |
| manifest/证据门禁 | `scripts/production_readiness.py` | **BROKEN（设计缺陷）**，见 17 章 |

## 2.7 领域与表格技术资产（v1.0–v1.4 累积）

| 能力 | 代码路径 / 数据表 | 状态 |
|---|---|---|
| 专业表格编辑引擎 | `frontend/src/components/**`（sheet-table、虚拟化）、`services/table_layout_service.py` | VERIFIED-IN-REPO（`sheet-table.test.tsx`、`layout_engine`） |
| 公式引擎（Lexer/Parser/AST + Decimal） | `services/formula_service.py`、`formula_graph.py` | VERIFIED-IN-REPO（`test_formula_engine.py`） |
| 增量计算 + 上下文绑定 | `evaluate_formulas_incremental`、`DocumentData.formula_context` | VERIFIED-IN-REPO（`test_formula_incremental.py`） |
| 规则/校验引擎 | `services/rule_service.py::validate_document_data` | VERIFIED-IN-REPO |
| 模板 Schema 与版本治理 | `models/template.py`、`services/template_service.py`、`templates/schemas/template.schema.json` | VERIFIED-IN-REPO（`test_v12_governance.py`） |
| 模板审核会签（**仅模板**） | `models/review.py`、`services/review_service.py`、`api/reviews.py` | VERIFIED-IN-REPO（`test_v13_review.py`） |
| 历史资料兼容与模板升级迁移 | `DocumentMigration`、`services/migration_service.py`、`migration_job_service.py` | VERIFIED-IN-REPO（`test_v13_migration_jobs.py`） |
| 资料版本与恢复 | `DocumentVersion`、`documents.py::restore` | VERIFIED-IN-REPO |
| 乐观锁并发保存 | `Document.version` + `test_v152_concurrency.py`/`test_v153_concurrency.py` | VERIFIED-IN-REPO |
| 文件/附件管理 | `models/attachment.py`、`services/storage.py`（local + S3） | VERIFIED-IN-REPO（`test_v13_s3_storage.py`） |
| 文件完整性巡检 | `services/integrity_service.py` | VERIFIED-IN-REPO |
| PDF / XLSX 导出 | `services/export_service.py`、`export_batch_service.py` | VERIFIED-IN-REPO（`test_pdf_pagination.py`） |
| Excel 导入 | `api/documents.py::import/preview`、`xlsx_service.py` | VERIFIED-IN-REPO |
| 用户/企业/租户/权限 | `models/user.py`、`organization.py`、`services/permission.py`、`organization_service.py` | VERIFIED-IN-REPO（`test_v15_tenant_security.py`） |
| 审计日志 | `models/audit.py`、`core/audit.py` | VERIFIED-IN-REPO |
| 资料目录模板应用 | `models/product.py::CatalogTemplate/ProjectCatalog`、`catalog_service.apply_catalog` | VERIFIED-IN-REPO（`test_v14_product.py`） |
| 批量生成任务 | `generation_service.py`（幂等、失败隔离、恢复、租户复核） | VERIFIED-IN-REPO |
| 质量检查（字段级） | `quality_service.py` | VERIFIED-IN-REPO |
| 工程工作台真实统计 | `workbench_service.py` | VERIFIED-IN-REPO（前端 `v14-product.test.tsx`） |

## 2.8 受保护清单（v2.0 禁止改动语义的资产）

以下模块在 v2.0 全阶段必须**行为不变**，只允许向后兼容扩展：

1. `payment_adapters.py` 验签/重放/未知态语义；
2. `commerce_service.py` 订单-支付-退款-订阅状态机与幂等；
3. `financial_audit.py` 只读性与金额不变量；
4. `ai_billing_service.py` 预算/成本/request_id 幂等；
5. `core/middleware.py` 安全头、限流、请求上下文；
6. `production_readiness.py` 的“缺证据必须阻断”原则（实现需修，原则不可删）；
7. `permission.py` 的租户+项目+成员三级校验链；
8. `formula_service.py` / `formula_graph.py` 的计算与缓存绑定；
9. `DocumentVersion` / `DocumentMigration` 的历史可追溯性。

## 2.9 不得复用的“伪资产”

| 看似已有 | 真实状态 | 结论 |
|---|---|---|
| 15 个 `templates/starter/*.json` | 全部标注 `standard_name = "示例（非法定标准）"`、`standard_code = ""`、`applicable_region = "示例（不限地区…）"` | **不是真实地区标准模板**，不得作为 v2.0 标准库交付物 |
| `Document.workflow_state` | 字段注释“预留审核/签认/流程扩展字段，MVP 不使用”，无任何读写路径 | 不能视为资料审核已实现 |
| `DocumentRelation` | 仅 `document_service.py:467` 在“复制资料”时写入 `relation_type="copy"`，无 API 暴露、无前端 | 不能视为资料关联已实现 |
| `document_categories` | 仅目录树（name/code/parent/sort），无标准、无必填数量、无部位绑定 | 不能视为资料计划 |
| `ProjectUnit` | 兼容表，未在结构树/API 中使用（结构树用 `StructureNode`） | 历史遗留，不要在其上扩展 |
| 前端 “浏览器兼容性 E2E” | `frontend/e2e/smoke.spec.ts` 用 `page.route` 拦截 API 并返回 mock | 是渲染冒烟，**不是业务端到端** |

## 2.10 资产复用结论

- v1.6.0 的真实底座是**“模板驱动的表格资料编制 + 平台治理”**，技术成熟度高、安全性好；
- 但其业务中心是**模板/表格/资料实例**，缺少**工程结构—工序—计划—验收—归档**的业务链；
- v2.0 应在此底座上**增加业务层与关联层**，不替换表格引擎、不重写公式/规则、不动支付与财务。
