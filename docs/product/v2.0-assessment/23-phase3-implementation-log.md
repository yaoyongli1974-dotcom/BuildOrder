# 23 · Phase 3 实施记录：资料关联与智能编制

> 分支 `phase3/relations-completeness`，起点 `ff60ec7`（= master，含 Phase 2 全部代码）。本阶段把资料从“孤立表格”变成“有关联、有来源、有缺项判定”的数据。

## 23.1 本阶段交付

| 类别 | 内容 |
|---|---|
| 迁移 | `b4c5d6e7f8a9_v2_0_3_relations.py`（down_revision `f2a3b4c5d6e7`） |
| 数据模型 | `document_relations` 扩 4 列 + 2 索引；`documents` 加 `plan_item_id` + 索引 |
| Service | `relation_service`、`completeness_service`；`plan_service.create_document_from_item`；`document_service` 自动填充白名单扩展与必填关联删除阻断 |
| API | `api/relations.py`（4 端点）、`api/completeness.py`（3 端点）、`POST /plans/{plan_id}/items/{item_id}:create-document` |
| 前端 | `api/relations.ts`、`api/plans.ts#createDocument`、`pages/DocumentRelations.tsx`、`pages/Completeness.tsx`、`DocumentEditor` 关联入口、`PlanCenter` 一键编制按钮、路由与菜单 |
| 测试 | `tests/test_v2_relations_completeness.py` 11 用例 |

## 23.2 关联语义（`relation_code`）

`document_relations.relation_type` 是 v1.x 的自由字符串（实际只有 `copy`）。本阶段新增 `relation_code` 作为**受控语义**，`relation_type` 同步写入同一值以保兼容：

| relation_code | 语义 | 参与环检测 |
|---|---|---|
| `basis` | 编制依据 | 是 |
| `prerequisite` | 必须先行完成 | 是 |
| `supports` | 支撑结论 | 是 |
| `summarizes` | 汇总下级 | 是 |
| `attachment` | 附件 | 否 |
| `corrects` | 更正 | 否 |
| `copy` | 复制（沿革 v1.x） | 否 |

约束（`relation_service.add_relation`）：

- 只允许**同项目**资料建立关联，目标不存在或跨项目统一返回 404（不泄露存在性）；
- 自关联 400 `RELATION_SELF`；重复三元组 409 `RELATION_EXISTS`；非法编码 422 `INVALID_RELATION_CODE`；
- 有序语义（上表前四类）做同编码有向环检测，命中 409 `RELATION_CYCLE`；
- `required=True` 的入边会阻断目标资料删除：409 `DOCUMENT_RELATION_REQUIRED`，必须先解除或作废关联。

> 设计取舍：只有“有序语义”参与环检测。`attachment`/`corrects`/`copy` 天然允许双向或多重指向，强行检测会误伤真实业务（如一份合格证同时作为多份报验的附件）。

## 23.3 完整性检查（复用 QualityRun）

`completeness_service.check_completeness(project_id, plan_id?)` 写入 `QualityRun(scope='project', rule_version='2.0.0')` 与 `QualityIssue`，**不新建问题表**，前端“质量检查/完整性检查”共用一套问题载体。

| rule_code | 级别 | 判定 |
|---|---|---|
| `plan_missing` | error | 计划项未豁免且无已通过资料（`completed`/`archived`） |
| `unscheduled_document` | info | 资料无 `plan_item_id`，不在任何计划项内 |
| `broken_link` | warning | `required=True` 关联的目标资料缺失或未通过 |
| `consistency_conflict` | warning | 资料部位与所属计划项部位不一致 |

`rule_version='2.0.0'` 与 v1.x 的 `1.4.0` 区分，历史运行不受影响；两个版本的 run 在同一 `QualityRun` 表共存，查询按版本过滤。

## 23.4 计划项一键编制

`POST /api/v1/plans/{plan_id}/items/{item_id}:create-document`（body 可选 `template_version_id` / `title`）：

1. 校验计划、计划项归属与状态（已生成 409 `PLAN_ITEM_HAS_DOCUMENT`；已豁免 409 `PLAN_ITEM_NOT_ACTIONABLE`）；
2. 解析模板版本：显式传入 → `template_service.get_active_version`（不存在 404 `TEMPLATE_VERSION_UNAVAILABLE`）；否则按 `item.template_code` 取模板当前版本；都解析不到 422 `TEMPLATE_VERSION_REQUIRED`；
3. 调用既有 `document_service.create_document`，自动填充额外上下文；
4. 回写 `item.document_id`、`item.status='in_progress'`、`doc.plan_item_id`，写 `PlanChangeLog(action='update', reason='由计划项生成资料')` 与审计；
5. 返回 `{plan_id, item_id, document_id, title, status(计划项), document_status(资料)}`。

**自动填充白名单**（`AUTOFILL_EXTRA_KEYS`）只允许事实性字段：`plan.category_code`、`plan.category_name`、`plan.location_name`、`plan.code`、`plan.due_date`、`process.name`、`process.stage`。

红线：施工日期、检测结果、验收结论、签名签章**不在白名单**，且测试用例显式断言 `inspection_conclusion` 未被填充。

## 23.5 本阶段修复的真实缺陷

| # | 缺陷 | 影响 | 处理 |
|---|---|---|---|
| 1 | `RelationEdge` schema 字段名为 `from_document_id/to_document_id`，service 返回 `source/target` | 关系图接口 500 `ResponseValidationError` | schema 改为 `id/source/target/relation_code/required` |
| 2 | `create_document_from_item` 返回 ORM 对象，与扁平 `PlanItemDocumentOut` 不匹配 | 一键编制 500 | 返回扁平 dict，并区分 `status`（计划项）与 `document_status`（资料） |
| 3 | `documents` PATCH 不允许修改 `structure_node_id` | 无法纠正错位资料，一致性规则不可达 | 扩展 allowlist 为 `title/code/status/structure_node_id`，并校验节点属于本项目（400 `INVALID_STRUCTURE_NODE`） |

第 3 项是**产品性变更**：资料改部位是真实业务操作（资料挂错单位工程/楼层），且完整性规则必须能捕获“资料部位≠计划项部位”。

## 23.6 验证结果（真实输出）

| 检查 | 命令 | 结果 |
|---|---|---|
| 迁移往返 | `alembic upgrade head → downgrade -1 → upgrade head`（SQLite） | `MIG_EXIT=0`，`b4c5d6e7f8a9 → f2a3b4c5d6e7 → b4c5d6e7f8a9` |
| Phase 3 用例 | `pytest tests/test_v2_relations_completeness.py` | **11 passed** |
| 全量后端 | `pytest` | **230 passed, 12 skipped**（292.89s） |
| 前端类型 | `npm run typecheck` | 无输出 |
| 前端 lint | `npx eslint`（9 个新改文件） | 0 error，4 warning（均为既有） |
| 前端单测 | `npm run test` | **18 files / 97 tests passed** |

## 23.7 已知未完成

1. **模板推荐（规则版）未实现**：本阶段只记录 `template_code` 并解析版本，未按目录/标准/工序自动推荐模板候选。
2. **完整性规则不可开关**：当前固定四类规则，路线图要求的“按项目关闭某类规则”未做。
3. **`broken_link` 仅覆盖 `required=True`**：非必填关联断裂不提示，属刻意取舍但需在 UI 说明。
4. **无跨项目引用检测**：关联被限制在同项目内，尚未支持“引用集团级标准资料”。
5. **前端无组件测试**：`DocumentRelations`、`Completeness` 仅通过 typecheck/lint，未写 RTL 用例。
6. **关系图未可视化**：`GET /projects/{id}/relation-map` 已提供数据，前端仅有表格视图，无图形视图。

## 23.8 对 Phase 4 的输入

- `documents.plan_item_id` 已建立“计划项 ↔ 资料”的正向链接，Phase 4 的检验批/材料/试验可用同样方式挂 `source_document_id`；
- `QualityRun/QualityIssue` 已成为统一问题载体，Phase 4 验收问题可直接复用；
- `required` 关联的“缺失即阻断”语义已跑通，可扩展到“验收前必须齐备材料证明与试验报告”；
- `AUTOFILL_EXTRA_KEYS` 白名单机制可直接增加 `inspection.*`、`material.*` 事实字段，但**不得**加入结论类字段。
