# 03 · 当前系统真实能力成熟度矩阵

> 分级严格按任务书口径。**判定依据是代码路径 + 权限 + 持久化 + 自动化测试**，不以页面存在、模型存在或文档声明为准。

## 3.1 分级定义

| 级别 | 定义 |
|---|---|
| **A** | 真实完整实现：后端 Service + API + 前端页面 + 数据库持久化 + 自动化测试，业务闭环成立 |
| **B** | 主要功能实现，但业务闭环不完整（缺少某一环、或仅在特定条件下成立） |
| **C** | 只有数据库模型、Service 或 API（缺一端，用户无法通过产品完成） |
| **D** | 只有前端页面、演示数据或模拟流程 |
| **E** | 尚未实现 |

## 3.2 平台与治理能力

| # | 能力 | 级别 | 关键实现 | 数据表 | API | 测试 | 未完成内容 |
|---|---|---|---|---|---|---|---|
| 1 | 用户注册/登录/刷新/登出 | **A** | `services/auth_service.py`、`core/security`、Cookie 会话 | `users`、`refresh_tokens` | `/auth/register|login|refresh|logout|me` | `test_auth_hardening.py`、`test_v152_auth_security.py` | — |
| 2 | 企业组织与成员/邀请 | **A** | `organization_service.py` | `organizations`、`organization_members` | `/organizations*` | `test_v13_organizations.py` | — |
| 3 | 多租户隔离 | **A** | `permission.check_project_access`（组织+项目+成员三级）、`tenant_guard.py` | — | 全项目域 API | `test_v15_tenant_security.py` | — |
| 4 | 项目角色与能力 | **A** | `permission.py`（viewer/reviewer/editor/owner + 成员级 permission 覆盖） | `project_members` | `/projects/{id}/members` | 同上 | 缺“监理/建设单位”这类**业务角色**（现为通用角色） |
| 5 | 配额与套餐权益 | **A** | `billing_service.py`、`organization_service.check_quota` | `plans`、`subscriptions`、`quota_policies`、`usage_metrics` | `/billing/*` | `test_v14_product.py` | — |
| 6 | 审计日志 | **A** | `core/audit.py`、`AuditLog` | `audit_logs` | `/projects/{id}/audit-logs` | 多处覆盖 | 审计不可导出为独立报表（仅列表） |
| 7 | 文件/附件 | **A** | `services/storage.py`（local/S3）、`integrity_service.py` | `document_attachments`、`storage_integrity_reports` | `/documents/{id}/attachments`、`/storage/integrity/*` | `test_v13_s3_storage.py` | 无附件业务分类（材质证明/复试报告/照片等） |
| 8 | 支付/退款/订阅 | **A（代码）/ NOT_VERIFIED（外部）** | `commerce_service.py`、`payment_adapters.py` | `orders`、`payments`、`refunds`、`commerce_ledger` | `/commerce/*` | `test_v15_commerce.py`、`test_v160_payment_sandbox.py` | 真实商户未验证 |
| 9 | 财务审计 | **B** | `financial_audit.py` | 只读跨表 | CLI | `test_v160_financial_audit.py` | CI `no such table: orders` 未修复 |
| 10 | AI 建议与计费 | **B** | `ai_service.py`、`ai_billing_service.py` | `ai_suggestions`、`ai_calls`、`ai_budgets` | `/ai/*`、`/projects/{id}/documents/{id}/ai-suggestions` | `test_v15_ai.py`、`test_v156_ai_billing.py` | 仅“单字段建议 + 单资料检查”，无目录/计划/缺项能力 |
| 11 | 备份恢复/灾备 | **B** | `scripts/`、CI 灾备 Job | — | — | `test_v15_dr.py` | 真实独立 PG 与 RPO/RTO 未验证 |
| 12 | 发布证据门禁 | **C（实现存在但不可满足）** | `scripts/production_readiness.py` | — | — | `test_v160_production_readiness.py` | 自引用 SHA 缺陷 + CI 失败，见 17 章 |

## 3.3 资料编制域能力

| # | 能力 | 级别 | 关键实现 | 数据表 | API | 测试 | 未完成内容 |
|---|---|---|---|---|---|---|---|
| 13 | 模板库与版本 | **A** | `template_service.py` | `templates`、`template_versions` | `/templates*` | `test_v12_governance.py` | 无“标准实体”绑定，`standard_code` 是自由文本 |
| 14 | 模板审核会签 | **A** | `review_service.py`、部分唯一索引保证单活跃审核 | `template_reviews`、`review_steps`、`review_comments` | `/templates/{id}/reviews`、`/reviews/*` | `test_v13_review.py` | **仅模板**，不适用于资料 |
| 15 | 表格编辑 + 公式 + 规则校验 | **A** | `formula_service.py`、`rule_service.py`、`table_layout_service.py` + 前端 sheet 组件 | `document_data` | `/documents/{id}/save|validate` | `test_formula_engine.py`、`test_layout_engine.py` | — |
| 16 | 资料创建/编辑/版本/恢复 | **A** | `document_service.py` | `documents`、`document_data`、`document_versions` | `/documents/*` | `test_e2e.py`、`test_v152_concurrency.py` | 状态仅有 draft/editing/completed/archived |
| 17 | 自动填充工程信息 | **A（范围有限）** | `document_service.compute_autofill`（`AUTOFILL_SOURCES` 11 个字段 + 结构名/部位名） | — | 创建/保存时 | `test_e2e.py` | 无“部位/工序/日期/标准条文”自动带入 |
| 18 | 资料目录 | **A（仅分类树）** | `catalog_service.apply_catalog` | `catalog_templates`、`project_catalogs`、`document_categories` | `/catalogs*`、`/projects/{id}/catalog/apply` | `test_v14_product.py` | 目录节点无“应做数量/关联模板/部位/标准”语义 |
| 19 | 批量生成资料 | **B** | `generation_service.py`（幂等、失败隔离、心跳恢复） | `generation_jobs`、`generation_job_items` | `/projects/{id}/generation-jobs` | `test_v14_product.py` | 由用户指定模板+数量，**不由工序/计划驱动** |
| 20 | 质量检查 | **B** | `quality_service._check_document`（14 类规则） | `quality_runs`、`quality_issues` | `/projects/{id}/quality/*` | `test_v14_product.py` | 只做**字段级/重复/版本漂移/基础信息冲突**；无“应做未做”完备性检查 |
| 21 | 工程工作台 | **B** | `workbench_service.build_workbench`（真实 DB 统计） | 跨表 | `/projects/{id}/workbench` | 前端 `v14-product.test.tsx` | “待办”来自 draft/editing 资料，**不是资料计划任务** |
| 22 | 资料台账 | **C** | 仅工作台 `status_counts`/`completion_rate`/`categories` | — | 同 21 | 同 21 | 无独立台账（可按部位/工序/责任人/状态/时间多维查询） |
| 23 | 批量导出 | **B** | `export_batch_service.py`（zip/manifest） | `export_batches` | `/projects/{id}/export-batches` | `test_v14_product.py` | 是“多文件打包”，**不是组卷**（无卷、无卷内目录、无档号） |
| 24 | PDF/XLSX 单份导出 | **A** | `export_service.py` | `export_jobs` | `/documents/{id}/export/*` | `test_pdf_pagination.py` | — |

## 3.4 工程业务域能力（v2.0 核心缺口）

| # | 能力 | 级别 | 现状证据 | 缺什么 |
|---|---|---|---|---|
| 25 | 工程项目 | **A** | `models/project.py`（5 方单位、面积、层数、工期、manager）、`api/projects.py` 12 个端点、归档只读 | 无 `region_code`、无 `professional_category`、无 `standard_set` 绑定 |
| 26 | 单位工程 / 工程结构树 | **B** | `StructureNode`（`node_type` 自由字符串，`unit/branch/subitem/inspection/...`）、`api/structures.py`（增删改+排序） | `node_type` 无受控枚举与语义约束；无“分部-子分部-分项-检验批”的**专业划分规则**；`ProjectUnit` 兼容表未使用 |
| 27 | 施工部位（楼栋/楼层/区域） | **C** | 只能靠 `StructureNode` 自由建节点，`compute_autofill` 仅取 `unit_name`/`part` | 无部位类型约束、无“部位×分项”矩阵、无部位树与检验批绑定 |
| 28 | 地区/专业标准库 | **E** | 仅 `Template.standard_code/standard_name/standard_version` 自由文本；`StandardClause` 是**条文文本库**（AI 引用用） | 无 `Standard`/`StandardVersion`、无发布主体/实施日期/有效状态/适用范围、无标准—模板关联 |
| 29 | 施工工序 | **E** | 无任何模型/表/API/页面 | 全部 |
| 30 | 工序依赖 | **E** | 无 | 全部 |
| 31 | 工序→资料规则 | **E** | 无 | 全部 |
| 32 | 资料计划 | **E** | 无 `DocumentPlan`；工作台“待办”由资料状态反推 | 全部（计划生成、去重、变更留痕、完成率） |
| 33 | 资料任务 | **E** | 无 | 全部 |
| 34 | 资料关联（业务语义） | **C** | `DocumentRelation` 表存在，仅“复制资料”写 `relation_type="copy"`，无 API、无前端 | 关联类型体系、前置条件、冲突检查、缺失识别 |
| 35 | 检验批 | **D** | 仅 `templates/starter/tpl-qua-005.json`“检验批质量验收记录基础示例”+ `StructureNode.node_type` 可填 `inspection` | 无 `InspectionBatch` 实体、无划分规则、无验收结论 |
| 36 | 原材料进场/报验/复验 | **D** | 仅示例模板 `tpl-mat-004`（材料进场验收记录） | 无 `MaterialRecord`、无批次/炉批号/复试联动 |
| 37 | 试验检测报告 | **D** | 仅示例模板 `tpl-trn-014`、`tpl-sit-010` | 无 `TestRecord`、无委托—报告—部位关联 |
| 38 | 资料审核/整改/签认 | **E（资料域）** | `Document.workflow_state` 注释“MVP 不使用”；`TemplateReview` 仅模板 | 审核任务、意见、退回重提、签认记录、版本留痕 |
| 39 | 电子签名/签章 | **E** | 无 | 且**不得**宣称法定效力 |
| 40 | 资料组卷/卷内目录/档案移交 | **E** | `export_batches` 仅打包下载 | 卷、卷内目录、档号、移交清单、追溯 |

## 3.5 关键事实校核（用于否决“已完成”的误判）

| 可能被误判为已完成 | 反驳证据 |
|---|---|
| “有审核流程” | `models/review.py` 全部外键指向 `template_reviews`；`api/reviews.py` 路径为 `/templates/{template_id}/reviews`；资料无审核 API |
| “有资料关联” | `grep DocumentRelation backend/app` 仅命中模型定义、`__init__` 导出、`document_service.py:467` 复制时写入；无读接口 |
| “有资料目录即有计划” | `catalog_service._flatten` 只产出 `code/name/parent_code/sort_order`；`CatalogTemplate` 字段无 `required_qty`/`template_id`/`structure_node` |
| “有质量检查即验收闭环” | `quality_service` 不产生 `inspection_batches`，不判定“应做未做”，验收结论无字段承载 |
| “有 E2E” | `frontend/e2e/smoke.spec.ts` 用 `page.route('**/api/v1/**')` 返回 mock，仅验证渲染 |
| “有标准模板” | 15 个 starter 模板 `standard_name` 均为“示例（非法定标准）” |

## 3.6 汇总

| 级别 | 数量 | 代表能力 |
|---|---|---|
| A | 16 | 认证、租户、权限、模板治理、模板审核、表格/公式/规则、资料版本、附件、导出、支付、订阅、审计、资料目录应用 |
| B | 8 | 工程结构树、批量生成、质量检查、工作台、财务审计、AI 建议、自动填充 |
| C | 4 | 发布门禁、资料台账、施工部位、资料关联 |
| D | 3 | 检验批、材料、试验（均只有示例模板） |
| E | 9 | 工序、工序依赖、工序规则、资料计划、资料任务、资料审核、签认、组卷、移交 |

**一句话结论：v1.6.0 是一个成熟度很高的“资料编制工具 + 平台底座”，但在“工程业务链”上基本处于空白（工序/计划/验收/审核/组卷全为 E）。**
