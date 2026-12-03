# 16 · 数据迁移与兼容

> 铁律：**不清库、不重建、不破坏 API、不绕过租户隔离。** 所有变更走 Alembic，带 `upgrade` 与 `downgrade`，带校验 SQL。

## 16.1 受保护数据清单

| 类别 | 表 | 保护要求 |
|---|---|---|
| 身份/组织 | `users`、`organizations`、`organization_members`、`refresh_tokens` | 不删列、不改唯一约束语义 |
| 工程 | `projects`、`project_members`、`project_structure_nodes` | 只加列；`node_type` 值不改写 |
| 模板 | `templates`、`template_versions` | 版本快照不可变 |
| 资料 | `documents`、`document_data`、`document_versions`、`document_categories`、`document_relations` | 内容字节不变；`document_data.data/cells/formula_cache` 不动 |
| 附件 | `document_attachments` + 对象存储 | 路径/哈希不变 |
| 审核（模板） | `template_reviews`、`review_steps`、`review_comments` | 不动 |
| 商业 | `orders`、`payments`、`refunds`、`commerce_ledger`、`subscriptions` | **完全不动** |
| AI 计费 | `ai_calls`、`ai_budgets`、`ai_price_versions` | 不动 |
| 审计 | `audit_logs` | 只增不删 |
| 质量 | `quality_runs`、`quality_issues` | 旧 `rule_code` 语义不变 |

## 16.2 迁移策略总则

1. **Expand–Migrate–Contract（扩展—回填—收敛）**，但 v2 第一阶段**只做 Expand**，不做 Contract（不删旧列）。
2. 新列一律 `NULL` 或带默认值；不在同一迁移中回填大数据量（回填放独立、可重入脚本）。
3. 每个迁移 revision 必须：
   - 有 `downgrade()`；
   - 在 CI 的 `migration-sqlite` 与 `backend-postgres` 上跑通；
   - 附 `scripts/verify/v2_<phase>_checks.py` 校验。
4. **迁移前备份**：复用现有 PG 灾备脚本；生产迁移必须先快照。
5. 迁移与代码发布顺序：**先迁移（向后兼容）→ 再发后端 → 再发前端**。

## 16.3 分阶段迁移矩阵

| 阶段 | 迁移动作 | 类型 | 回滚 |
|---|---|---|---|
| P1 | `projects` +3 列；`project_structure_nodes` +3 列 + 索引；`document_categories` +4 列；`templates` +1 列；`catalog_templates` +3 列；`project_members` +1 列 | 加列/加索引 | DROP COLUMN（新列无数据依赖） |
| P1 | 新建 `standards`、`standard_versions`、`standard_applicability`、`standard_sets`、`standard_set_members` | 建表 | DROP TABLE（空表或仅平台数据，先导出种子） |
| P2 | 新建 `construction_processes`、`process_dependencies`、`process_document_rules`、`document_plans`、`document_plan_items`、`plan_change_logs`；`documents` +3 列 | 建表/加列 | DROP TABLE / DROP COLUMN |
| P3 | `document_relations` +3 列 + 唯一索引；回填 `relation_code='copy'` | 加列/回填 | 删列（`relation_type` 仍在） |
| P4 | 新建 `inspection_batches`、`material_records`、`test_records`、`acceptance_records`、`approval_tasks`、`approval_records`、`signature_records`；`documents` +`stale_review` | 建表/加列 | DROP |
| P5 | 新建 `archive_volumes`、`archive_items` | 建表 | DROP |
| P6 | `ai_suggestions` +`scope`/`sources`/`confidence` | 加列 | DROP COLUMN |

**没有任何阶段删除现有表或列。**

## 16.4 校验 SQL（每个迁移必须执行）

```sql
-- 通用：行数守恒
SELECT 'documents', count(*) FROM documents;

-- P1：新列全 NULL 是允许的
SELECT count(*) FROM projects WHERE region_code IS NOT NULL;  -- 记录回填进度
SELECT count(*) FROM project_structure_nodes WHERE path IS NULL;  -- 回填待办

-- P3：relation_code 回填完整性
SELECT count(*) FROM document_relations WHERE relation_code IS NULL;  -- 应为 0
SELECT count(*) FROM document_relations WHERE relation_type = 'copy' AND relation_code <> 'copy';  -- 应为 0

-- 外键孤儿检查（新表）
SELECT count(*) FROM document_plan_items i
LEFT JOIN document_categories c ON c.id = i.category_id
WHERE c.id IS NULL;   -- 应为 0

-- 租户隔离抽检：计划项与项目一致
SELECT count(*) FROM document_plan_items i
JOIN document_plans p ON p.id = i.plan_id
JOIN document_categories c ON c.id = i.category_id
WHERE c.project_id <> p.project_id;   -- 应为 0

-- 资料与计划项同项目
SELECT count(*) FROM documents d
JOIN document_plan_items i ON i.id = d.plan_item_id
WHERE d.project_id <> (SELECT project_id FROM document_plans WHERE id = i.plan_id);  -- 应为 0
```

## 16.5 结构树 `node_type` 的兼容处理

| 旧值 | 处理 |
|---|---|
| `unit`/`branch`/`subitem`/`inspection` | 保留；`inspection` 显示为“检验批”，写入时映射为 `inspection_batch`（读时兼容） |
| 其他任意值 | 保留原值，响应带 `legacy: true`；前端显示“待归类” |
| 空值 | 视为 `unit`（现默认值） |

**不做数据清洗**：清洗会改变用户依赖的树结构与资料归属。

## 16.6 资料状态兼容

| 旧状态 | 新系统行为 |
|---|---|
| `draft` | 不变 |
| `editing` | 不变 |
| `completed` | 不变；可提交审核 |
| `archived` | 不变；只读 |
| （无） | 新增 `reviewing`/`approved` 仅由新流程写入 |

**旧前端**若仍只渲染 4 种状态，遇到 `reviewing/approved` 会显示未知 → 因此**前后端必须同批发布**，或后端在旧版本前端请求时做状态映射（`Accept-Version` 头方案，见 16.8）。

## 16.7 模板与历史资料

| 场景 | 策略 |
|---|---|
| 模板发布新版本 | 历史资料仍指向旧 `template_version_id`，可正常打开/导出 |
| 模板被归档 | 历史资料仍可打开；新建禁止选择 |
| 模板加 `standard_id` | 旧模板该列为 NULL，不阻断任何行为 |
| 目录节点加 `required_qty` | 旧目录为 NULL，**不产生计划项**（避免突然生成） |
| 标准换版 | 只提示，不自动迁移资料；迁移需走 `DocumentMigration` 人工确认 |

## 16.8 API 兼容策略

| 变更类型 | 策略 |
|---|---|
| 新增响应字段 | 直接加（前端忽略未知字段） |
| 新增请求可选字段 | 直接加 |
| 枚举新增值 | 后端先发；前端 2 周内适配；期间旧前端可用 `?status=draft,editing,completed,archived` 过滤 |
| 字段语义变更 | 新增字段 + 旧字段保留 6 个月 |
| 删除端点 | 禁止（v2 内） |

## 16.9 双模期（旧资料 vs 新计划）

P2 上线后，系统同时存在：

- **旧模式资料**：`plan_item_id IS NULL`，用户手动创建；
- **新模式资料**：由计划项生成。

处理：

| 位置 | 行为 |
|---|---|
| 资料列表 | 显示“来源：计划 / 手工”标签 |
| 工作台待办 | 只统计计划项；手工资料收入“其他资料” |
| 完整性检查 | 手工资料可被 `completeness` 识别为“计划外资料”，提示归类，**不报错** |
| 台账 | 两者都计入“实有”，但完成率分母仍以计划项为准 |
| 迁移 | 提供“将手工资料挂接到计划项”的工具（人工确认，不自动） |

## 16.10 迁移风险与回滚

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| 迁移超时（大表加索引） | 中 | 发布延迟 | `CREATE INDEX CONCURRENTLY`（PG）；分阶段 |
| 回填脚本中断 | 中 | 数据不一致 | 幂等脚本 + 进度表 + 可重跑 |
| `relation_code` 回填遗漏 | 低 | 关联查询缺失 | 校验 SQL + 默认值 `copy` |
| 旧前端遇新状态 | 中 | UI 显示异常 | 同批发布 / 状态映射 |
| 计划项唯一索引冲突 | 中 | 生成失败 | 先去重预览 + 幂等 |
| 租户越权（新表查询漏 project_id） | 低 | 严重 | 代码评审清单 + 集成测试（跨租户 404 用例） |

**回滚原则**：代码回滚 + 迁移 `downgrade`（仅删新列/新表）；**绝不回滚用户数据**。若新表已有业务数据，`downgrade` 前必须先导出。

## 16.11 迁移验收清单

- [ ] `alembic upgrade head` 在 SQLite 与 PG16 通过
- [ ] `alembic downgrade -1` 可执行且不丢旧数据
- [ ] 行数守恒（迁移前后 `documents`/`document_data` 计数一致）
- [ ] 校验 SQL 全部为 0 或符合预期
- [ ] 旧资料可打开、可保存、可导出（回归测试）
- [ ] 旧 API 响应字段未减少（快照对比）
- [ ] 跨租户访问返回 404
- [ ] 生产迁移前备份已完成并校验
