# 26 · Phase 6 实施记录：AI 辅助与最终交付

> 分支 `phase6/ai-assist`，起点 `26c3230`（= master，含 Phase 0–5 全部代码）。
> **本阶段不新增表、不新增迁移、不调用任何外部大模型**，所有能力均为规则推导，可零成本回滚。

## 26.1 为什么是“规则推导”而不是“调用大模型”

v1.6.0 已有完整的 AI 供应商抽象（`ai_model_adapters.py`：本地规则 provider、HTTP provider、熔断、限流）、计费与预算（`ai_billing_service`）、建议与人工确认（`ai_service.suggest/decide`）。Phase 6 的目标不是再造一条模型链路，而是回答：

> 当编制人面对 150 个计划项时，系统能告诉他“先做哪个、为什么缺、依据哪条、模板用哪个”吗？

这些问题的答案**本来就存在于系统数据里**（计划项、完整性规则、标准条文、模板库），不需要生成式模型。因此本阶段：

| 能力 | 实现方式 | 是否可追溯到数据 |
|---|---|---|
| 模板推荐 | 模板库字段打分 | 是（返回 `match_reason` + `score`） |
| 缺项解释 | 复用 `completeness_service` 的 `QualityIssue` | 是（`basis = completeness v2.0.0 / {rule_code}`） |
| 冲突检查 | 同上，过滤 `consistency_conflict` / `broken_link` | 是 |
| 条文解释 | 直读 `standard_clauses` 原文 | 是（含 `source_document` / `source_url` / `version`） |
| 用量 | 复用 `ai_billing_service` | 是 |
| 多项目视图 | 聚合计划项统计 | 是 |

**红线**：所有响应都带 `source: "rules"` 或 `disclaimer`；条文查询未命中返回 404 `CLAUSE_NOT_FOUND`，**不允许生成“看似条文”的文本**。

## 26.2 后端交付

| 文件 | 内容 |
|---|---|
| `backend/app/schemas/assist.py` | `TemplateCandidate`、`TemplateRecommendationItem/Out`、`ExplanationItem/Out`、`ClauseItem/ClauseQueryOut`、`PortfolioProject/PortfolioOut`、`AssistUsageOut` |
| `backend/app/services/assist_service.py` | `template_recommendations`、`missing_explanations`、`conflict_explanations`、`query_clauses`、`portfolio`、`usage` |
| `backend/app/api/assist.py` | 6 个只读端点 |
| `backend/tests/test_v2_assist.py` | 8 个用例 |

### 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/projects/{id}/assist/template-recommendations` | 对缺模板的计划项给候选（最多 3 个） |
| GET | `/api/v1/projects/{id}/assist/explanations` | 四类完整性问题的解释与下一步动作 |
| GET | `/api/v1/projects/{id}/assist/conflicts` | 仅部位冲突与必填关联断裂 |
| GET | `/api/v1/projects/{id}/assist/clauses` | 条文原文 + 出处 + 免责声明 |
| GET | `/api/v1/projects/{id}/assist/usage` | 预算与用量 |
| GET | `/api/v1/organizations/{id}/portfolio` | 企业多项目完成率 |

### 模板推荐打分

专业一致 +3、模板名包含目录名 +3、目录编码包含 +2、标准一致 +2，降序取前 3。仅当计划项的 `template_code` 为空、或模板库中不存在该编码时才给候选（避免“已有模板还推荐”）。

### 权限

全部走 `check_project_access(min_role='viewer')`；企业视图走 `check_org_access(min_role='viewer')`。非成员 403，跨租户不可见。

## 26.3 测试中发现并修复的问题

| # | 问题 | 影响 | 处理 |
|---|---|---|---|
| 1 | 模板池条件原为 `Template.status == 'active'` | 通过 `publish: true` 创建的模板状态不是 `active`，候选恒为空 | 改为 `status != 'archived'` |
| 2 | 测试用 `:create-document` 时未传模板版本，而计划项的 `template_code` 不存在 | 422 `TEMPLATE_VERSION_REQUIRED`，用例无法构造冲突 | 测试辅助改为返回 `(tpl, version_id)`，冲突/企业视图用例显式传版本 |

## 26.4 验证结果（真实）

| 检查 | 命令 | 结果 |
|---|---|---|
| Phase 6 用例 | `pytest tests/test_v2_assist.py` | **8 passed** |
| 全量后端 | `pytest -q` | **253 passed, 12 skipped**（338.07s，`FULL_EXIT=0`） |
| 迁移 | — | 本阶段无迁移，`alembic check` 不受影响 |
| 前端类型 | `npm run typecheck` | **0 错误**（`TSC_EXIT=0`） |
| 前端 lint | `npx eslint` 新增/修改文件 | **0 error**，3 条既有 `react-refresh` warning |
| 前端测试 | `npm run test` | **21 files / 105 tests passed**（182.17s） |

## 26.5 前端交付

| 文件 | 内容 |
|---|---|
| `frontend/src/api/assist.ts` | 6 个端点的类型与调用 |
| `frontend/src/pages/Assist.tsx` | 项目内「AI 辅助」：模板推荐 / 缺项解释 / 冲突检查 / 条文查询 / 用量 |
| `frontend/src/pages/Portfolio.tsx` | 企业多项目视图 |
| `frontend/tests/phase6-smoke.test.tsx` | 渲染冒烟 |

接线：`App.tsx` 新增 `projects/:id/assist`、`portfolio`；`AppLayout.tsx` 项目内「AI 辅助」与全局「多项目视图」。

**展示约束**：条文区必须原样展示 `disclaimer`；推导区必须带「规则推导，非 AI 生成」标签。

**契约差异（以后端 schema 为准，非缺陷）**：

| # | 差异 | 前端处理 |
|---|---|---|
| 1 | `AssistUsageOut.budgets/usage` 在 schema 中是 `list[dict]`/`dict`，未约束子字段 | 按 `budget_usage`/`usage_summary` 实际返回补类型 |
| 2 | `PortfolioOut` 无组织级 `overdue` 字段，只有每项目 `overdue` | 页面按 `projects[].overdue` 求和展示 |
| 3 | `ExplanationItem.category_code/location_name` 后端恒为 `None` | 「资料」列回退展示 `document_title` |
| 4 | 模板推荐/解释支持 `plan_id`，页面未加计划筛选器 | API 层已支持，页面后续可加 |

## 26.6 已知未完成

1. **未接入真实大模型**：本阶段刻意只做规则推导；`ai_model_adapters.HttpModelProvider` 的端到端验证仍是 NOT_VERIFIED（需要真实供应商密钥与账单）。
2. **模板推荐未使用向量检索**：当前是字段打分，模板量大时会退化为精确匹配 + 包含匹配。
3. **条文库为空**：`standard_clauses` 需要管理员导入，仓库内无真实条文数据；未导入时条文查询返回空列表（不是错误）。
4. **多项目视图上限 100 个项目**：超过时截断，未做分页。
5. **前端无 E2E**：仍是组件级冒烟，不是业务端到端。
6. **未做的“AI 能力”**：表格自动填写、识图、图纸管理——这些属于 v2.1 及以后，且必须解决“事实来源可追溯”问题后才可上线。

## 26.7 回滚方式

Phase 6 全部是**新增只读端点 + 新增页面**，无迁移、无表结构变更、无数据写入路径：

- 删除 `api/assist.py` 的注册即可关闭全部能力；
- 前端移除两条路由与两个菜单项；
- 不影响 Phase 0–5 的任何功能。

这是本项目唯一一个“零数据风险”的阶段。
