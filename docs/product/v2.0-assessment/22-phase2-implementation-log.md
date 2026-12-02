# 22 · Phase 2 实施记录：施工工序与资料计划

> 分支 `phase2/process-plan`，基线 `2f0422d`（Phase 1 完成）。目标：让「工序 → 规则 → 资料计划 → 我的任务」这条链真正跑起来。

## 22.1 交付范围

| 层 | 交付物 |
|---|---|
| 数据模型 | 6 张新表：`construction_processes`、`process_dependencies`、`process_document_rules`、`document_plans`、`document_plan_items`、`plan_change_logs` |
| 迁移 | `f2a3b4c5d6e7_v2_0_2_process_plan.py`（down_revision `e1f2a3b4c5d6`），含全部唯一约束与索引，`downgrade` 逆序删除 |
| Schema | `app/schemas/process.py`、`app/schemas/plan.py` |
| Service | `process_service.py`（CRUD、自动编号、依赖环检测、前置阻断、开始/完成状态机、规则 CRUD）、`plan_service.py`（生成、幂等、变更日志、汇总、我的任务） |
| API | `api/processes.py`（13 端点）、`api/plans.py`（9 端点） |
| 前端 | `api/processes.ts`、`api/plans.ts`、`pages/ProcessList.tsx`、`pages/PlanCenter.tsx`、`pages/MyTasks.tsx`；项目 tab「施工工序」「资料计划」，全局菜单「我的任务」 |
| 测试 | `backend/tests/test_v2_process_plan.py`（12 用例） |

## 22.2 关键设计落地

### 计划生成依据（顺序固定）

1. **目录来源**：项目 `document_categories` 中 `required_qty` 非空且 > 0 的节点；
2. **部位展开**：`LOCATION_TYPES = (unit, building, floor, zone, part)` 的结构节点；可用 `scope.node_ids` 收窄；
3. **工序规则覆盖**：`process_document_rules` 中 `active=true` 的规则，同 `(category_code, location)` 键**覆盖**目录来源，用于补齐模板与份数；
4. 去重键 `(category_code, location_key)`，`required_qty <= 0` 的候选被丢弃。

`required_qty` 的语义沿用 Phase 1 定义：**每个部位应做份数；NULL 表示不参与计划**。这保证了 v1.6.0 时代手工建的旧目录不会突然长出计划项。

### 幂等与变更留痕

- 计划以「项目 + 计划编码」唯一活动计划；重复 commit 只补新增键，返回 `created=0 / skipped=N`；
- 每次生成写一条 plan 级 `PlanChangeLog(action=create)`（`after.created` 记录本次新增数）+ 审计 `plan.generate`；
- 计划项调整必须带 `reason`（Pydantic `min_length=1`），写 `before/after` 快照；
- `approved` / `waived` 需要 `reviewer` 及以上角色。

### 状态机

- 工序：`pending → in_progress → completed`，另有 `paused` / `cancelled`；已完成或已取消不可再开始；
- 前置校验只对 `finish_to_start` 生效；被阻断时返回 `409 PREDECESSOR_NOT_COMPLETED` 与 `details.process_ids`，前端弹原因框后带 `force` 重试；
- 计划项：`pending / in_progress / submitted / approved / waived / not_applicable`。

### 权限与隔离

- 全部端点复用 `check_project_access`（工序/计划需要 `editor`）+ `check_project_writable`；
- `/me/tasks` 只返回当前用户被指派、且其可访问项目集合内的计划项；
- 跨项目依赖返回 `400 CROSS_PROJECT_DEPENDENCY`；引用其他项目部位返回 `400 INVALID_STRUCTURE_NODE`。

## 22.3 验证结果（真实执行）

| 项 | 结果 |
|---|---|
| `pytest tests/test_v2_process_plan.py` | 12 passed（18.6s） |
| 全量后端 pytest | **219 passed / 12 skipped**（273.8s） |
| Alembic 往返（SQLite） | `upgrade head → downgrade -1 → upgrade head` 通过 |
| `npm run typecheck` | 通过（无输出） |
| `eslint`（本轮新文件） | 通过（无输出） |
| 前端单测 | 97 passed / 18 files（104.73s） |

测试覆盖：工序 CRUD 与自动编号、重复编码 409、依赖环/自身依赖、前置未完成阻断 + force、未开始不可完成、规则 CRUD、preview/commit/重复 commit 幂等、scope 收窄、未发布标准包阻断、空目录 `PLAN_EMPTY`、工序规则新增与覆盖、计划项调整/豁免 + 变更日志、summary 与 my_tasks、非成员 403、归档项目只读。

## 22.4 过程中修复的真实缺陷

1. `plan_service._accessible_project_ids` 使用链式 `.union()`，在 SQLAlchemy 2.x 下抛 `AttributeError: 'CompoundSelect' object has no attribute 'union'` —— 非管理员访问 `/me/tasks` 必崩。改为 `owned.union(member, org_projects)`。
2. `PlanItemOut` 缺少 `location_key`，前端按部位键去重会失败。
3. `TaskOut` 缺少 `overdue`，前端无法高亮逾期任务。

## 22.5 已知未完成（Phase 3/4 输入）

| 项 | 说明 |
|---|---|
| 计划项 → 资料实例 | 目前 `document_id` 为空；闭环 B 的「由计划项生成资料」在 Phase 3 实现 |
| 工序驱动自动化 | 工序 `:start` 不会自动生成任务，规则当前只在生成计划时被读取 |
| 甘特/工序网络视图 | 只有列表 + 依赖抽屉，无时间轴可视化 |
| 计划变更影响分析 | 结构树或目录变更后，不自动重算已有计划 |
| 标准包与目录绑定校验 | 计划可选任意已发布标准包，未校验目录是否属于该包 |
| 前端组件测试 | 三个新页面只有 typecheck + 全量回归，无组件级用例 |

## 22.6 对 Phase 3 的输入

- 计划项已具备 `document_id`、`template_code`、`required_qty`、`status`，Phase 3 只需补「生成资料 → 回写 document_id → 状态联动」；
- `quality_service` 的 `rule_code` 体系可直接承载完整性检查（缺项 = `plan_item.status != approved` 且无 `document_id`）；
- `document_relations` 的 `relation_code` 扩展留待 Phase 3 闭环 C 一并做。

## 22.7 合入记录

| 项 | 值 |
|---|---|
| 分支提交 | `fb20d8dac75b9c22d59c7ed539ec8939a9bd1011` |
| 分支 CI | Run 46940997839 — 18/18 Job success |
| 合入方式 | fast-forward `git push origin HEAD:master`（`2f0422d..fb20d8d`） |
| 合入后 master | `fb20d8dac75b9c22d59c7ed539ec8939a9bd1011` |

> 说明：GitHub 未为本次 master push 生成独立 Actions 运行（推送事件丢失，非代码问题）。已尝试 `workflow_dispatch` 补跑，但当前 PAT 缺 `actions: write` 权限（403）。因此本提交用于触发 master 门禁复跑，确保 master 头与 18 个 Job 的绑定关系可追溯。

