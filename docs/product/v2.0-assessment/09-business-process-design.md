# 09 · 四条核心业务闭环设计

> 本文件是 v2.0 的**验收对象定义**。每条闭环给出：参与角色、前端页面、API、Service、数据模型、状态机、权限、异常处理、自动化测试、验收标准。
> 所有表名/字段名与 `10-domain-model.md`、`11-database-er-design.md`、`12-api-design.md` 严格一致。

## 9.0 公共约定

### 状态机（全系统统一）

**资料状态 `documents.status`（保留旧值，仅扩展）**

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> editing: 首次编辑
  editing --> completed: 编制完成
  completed --> reviewing: 提交审核
  reviewing --> approved: 审核通过
  reviewing --> editing: 退回整改
  approved --> archived: 归档锁定
  archived --> [*]
  draft --> archived: 直接归档(兼容旧行为)
  completed --> archived: 直接归档(兼容旧行为)
```

**流程状态 `documents.workflow_state`**（v1.6.0 已预留字段，本轮启用）

| 取值 | 含义 | 允许的 `status` |
|---|---|---|
| `none` | 未进入流转（默认） | draft / editing / completed |
| `submitted` | 已提交待接单 | reviewing |
| `reviewing` | 审核中 | reviewing |
| `approved` | 已通过 | approved |
| `returned` | 已退回 | editing |
| `withdrawn` | 已撤回 | completed |

**计划项状态 `document_plan_items.status`**：`pending`（待开始）→ `ready`（可编制）→ `in_progress`（编制中）→ `submitted`（已提交）→ `approved`（已通过）；旁支 `waived`（不适用，需原因）、`cancelled`（计划取消）。

**审核任务状态 `approval_tasks.status`**：`pending` → `in_progress` → `approved` | `returned` | `cancelled`。

### 角色模型（业务角色，与 `permission.py` 通用角色并存）

| 业务角色 | 建议映射到现有 role | 说明 |
|---|---|---|
| 编制人 | editor | 编制、提交 |
| 自检人 | reviewer | 项目内自检 |
| 项目技术负责人 | reviewer/owner | 项目审核 |
| 监理工程师 | reviewer（新增 `reviewer_kind=supervisor`） | 验收与审核 |
| 建设单位代表 | viewer（新增 `reviewer_kind=client`） | 确认与签认 |
| 档案管理员 | owner | 组卷与移交 |

实现建议：**不推翻 `permission.py`**，在 `project_members` 上新增 `business_role` 字段（见 11 章），权限判断顺序为：`通用 role 能力` AND `业务角色允许的动作`。

### 编号与幂等

- 所有“生成类”接口必须接受 `Idempotency-Key`（沿用 `generation_service` 的 `idempotency_key` 模式）。
- 计划生成、批量生成、组卷生成必须做**幂等去重**：同一 `(plan_id, category_id, structure_node_id, process_id)` 只允许一条 `plan_item`（唯一索引）。

---

## 9.1 闭环 A：工程建立 → 工程结构 → 资料计划

### A.1 参与角色
企业管理员（建工程、选标准）、项目经理（划分结构）、资料员（生成计划、调整）。

### A.2 流程图

```mermaid
flowchart TD
  A1[创建工程<br/>名称/编号/五方单位] --> A2[选择工程类型<br/>房屋建筑]
  A2 --> A3[选择地区与专业<br/>陕西省 / 土建]
  A3 --> A4[选择适用标准<br/>DB 61/T 5121-2025]
  A4 --> A5[建立单位工程<br/>1#楼]
  A5 --> A6[按标准划分结构<br/>地基与基础/主体结构/装饰装修...]
  A6 --> A7[划分分项与检验批<br/>按楼层/区段]
  A7 --> A8[配置施工部位<br/>楼栋/楼层/变形缝]
  A8 --> A9[匹配资料目录<br/>标准→目录节点]
  A9 --> A10[生成资料计划<br/>预览→确认]
  A10 --> A11[形成待办任务<br/>按责任人/时间]
  A10 --> A12[人工调整计划<br/>增/删/改期/豁免]
  A12 --> A13[写入变更日志]
  A11 --> A14[计划完成率追踪]
```

### A.3 五个必须回答的问题

| 问题 | 答案（设计） |
|---|---|
| **资料计划依据是什么？** | 三层：① `standards` 版本 + `standard_applicability`（地区×专业×工程类型）；② `document_categories` 节点上的 `required_qty` 与 `template_code`；③ `process_document_rules`（工序规则，P2）。P1 阶段仅用①②，P2 叠加③。 |
| **如何适配地区与专业差异？** | 标准以“标准包”为单位（`standard_sets`），一个标准包绑定一组目录模板 + 专业分类。工程选择标准包后，计划只从该包生成。地区差异通过“不同标准包”实现，而不是代码分支。 |
| **如何避免重复生成？** | 唯一约束 `(plan_id, category_id, structure_node_id, process_id)` + `Idempotency-Key` + 生成前差异预览（只补缺失项，`mode=merge`）。重复点击返回同一 `plan_id`。 |
| **如何处理工程结构变化？** | 结构变更（新增分部/部位）触发“计划增量同步”，只新增缺失项，**不删除已有资料**；删除节点时计划项标记 `cancelled` 并保留历史；已被资料引用的节点禁止硬删除（改为 `archived` 标志）。 |
| **如何记录计划变更？** | `plan_change_logs`（`plan_item_id`, `change_type`=create/update/waive/cancel/reschedule, `before`, `after`, `reason` 必填, `operator_id`, `created_at`）。 |
| **如何追踪完成情况？** | 以 `plan_items` 为分母：`completion = approved_count / (total - waived)`；按分部/部位/专业/责任人四维聚合。 |

### A.4 数据模型（本节涉及）

```sql
-- 已有，扩展
projects(+region_code, +professional_category, +standard_set_id)
project_structure_nodes(+node_type 受控, +attributes jsonb, +path)
document_categories(+catalog_node_code, +required_qty, +template_code, +standard_clause_refs jsonb)

-- 新增（P1）
standards(id, code, name, issuer, category, status)
standard_versions(id, standard_id, version, publish_date, effective_date, expiry_date, scope, source_url)
standard_applicability(id, standard_version_id, region_code, professional_category, engineering_type)
standard_sets(id, code, name, region_code, professional_category, engineering_type, status)
standard_set_members(set_id, standard_version_id, role)

-- 新增（P2）
document_plans(id, project_id, standard_set_id, version, status, generated_by, generated_at)
document_plan_items(id, plan_id, category_id, structure_node_id, process_id, template_id, required_qty, due_date, owner_id, status, source, rule_code, reason)
plan_change_logs(id, plan_item_id, change_type, before jsonb, after jsonb, reason, operator_id, created_at)
```

### A.5 API

| 方法 | 路径 | 说明 | 权限 |
|---|---|---|---|
| POST | `/api/v1/projects/{id}/plans:generate` | 生成计划（body: `standard_set_id`, `mode=preview|commit`, `scope`） | owner/editor |
| GET | `/api/v1/projects/{id}/plans` | 计划列表（含版本） | read |
| GET | `/api/v1/projects/{id}/plans/{plan_id}/items` | 计划项分页（专业/分部/部位/状态/责任人筛选） | read |
| PATCH | `/api/v1/plans/{plan_id}/items/{item_id}` | 调整（due_date/owner_id/required_qty/status）**必须带 reason** | editor+ |
| POST | `/api/v1/plans/{plan_id}/items/{item_id}:waive` | 豁免（必须带 reason） | reviewer+ |
| GET | `/api/v1/projects/{id}/plans/summary` | 完成率/缺项/逾期 | read |
| GET | `/api/v1/standards`、`/standards/{id}/versions` | 标准查询 | read（平台级） |
| POST | `/api/v1/admin/standards` | 标准上架 | system_admin |

### A.6 Service

`plan_service`（新）：
- `generate_plan(project, standard_set, mode, scope, idempotency_key)` → 读 `document_categories`×`project_structure_nodes` 笛卡尔积 + 规则过滤 → 差异比对 → 预览或写入；
- `sync_plan_after_structure_change(project_id, node_id, change_type)`；
- `summary(project_id, group_by)`；
- `assert_plan_item_mutable(item)`。

### A.7 异常处理

| 异常 | 处理 |
|---|---|
| 未选标准包 | 400 `STANDARD_SET_REQUIRED`，前端引导选标准 |
| 标准包无目录节点 | 400 `STANDARD_SET_EMPTY` |
| 结构树为空 | 400 `STRUCTURE_EMPTY` |
| 重复生成 | 返回既有 plan（幂等），不报错 |
| 结构变更导致计划项失效 | `cancelled` + 日志，不删资料 |
| 已归档工程 | 403 只读（复用 `check_project_writable`） |

### A.8 自动化测试

- `test_v2_plan_generation.py`：空结构报错 / 正常生成数量正确 / 幂等重复调用 / 预览不落库 / 结构新增后增量补齐 / 节点删除后计划项 cancelled 且资料保留。
- `test_v2_plan_permissions.py`：viewer 不能生成；跨租户 404；归档项目 403。

### A.9 验收标准

1. 新建陕西房建工程（含 1 个单位工程、6 个分部、20 个分项、按楼层检验批），一次生成 ≥150 条计划项；
2. 同一请求重复提交不产生重复计划项；
3. 调整 3 条计划项的负责人与时间，变更日志可查且 reason 必填；
4. 删除一个部位后，相关计划项变 `cancelled`，已生成的资料仍可打开；
5. 计划汇总完成率 = 已通过 / (应做 − 豁免)，误差为 0。

---

## 9.2 闭环 B：施工工序 → 资料任务 → 资料编制

### B.1 参与角色
施工员（推进工序）、资料员（领取编制）、技术负责人（自检）。

### B.2 流程图

```mermaid
flowchart TD
  B1[创建/引用工序模板<br/>主体结构-钢筋-柱] --> B2[绑定施工部位<br/>1#楼 2F 柱]
  B2 --> B3[设置前置工序<br/>模板安装完成]
  B3 --> B4{前置是否完成?}
  B4 -->|否| B5[阻塞提示]
  B4 -->|是| B6[工序开始]
  B6 --> B7[匹配工序资料规则]
  B7 --> B8[生成资料任务<br/>写入 plan_items 或 task]
  B8 --> B9[资料员领取]
  B9 --> B10[系统选模板版本<br/>按 category+standard]
  B10 --> B11[自动填充<br/>工程/部位/工序/日期基准]
  B11 --> B12[填现场真实数据]
  B12 --> B13[校验<br/>规则+公式+关联]
  B13 --> B14{通过?}
  B14 -->|否| B12
  B14 -->|是| B15[保存版本]
  B15 --> B16[提交审核<br/>进入闭环 D]
```

### B.3 关键判断：工序是否真正驱动资料？

**当前：否。** 资料由用户手动 `create_document(template_version_id, ...)` 或 `generation_job(template_version_id, count)` 创建。模板是主语，工序不存在。

**目标：是。** 引入 `process_document_rules`，规则形如：

```json
{
  "process_code": "STR-REBAR-COLUMN",
  "trigger": "before_start | on_start | on_finish | before_inspection",
  "category_code": "04.02.01",
  "document_type": "material_report | test_report | inspection_batch | record",
  "template_code": "TPL-MAT-REBAR",
  "required_qty_per_location": 1,
  "offset_days": -1,
  "condition": {"professional": "土建", "height_gt": 0}
}
```

工序状态变化（`on_start`/`on_finish`）时，`process_service` 调用 `plan_service.materialize_from_process(process_instance)`，生成/更新 `plan_items`（`source='process_rule'`, `rule_code`）。**资料仍然通过计划项生成，避免出现“任务”与“计划”两套并行体系。**

### B.4 数据模型

```sql
-- 新增（P2）
construction_processes(
  id, project_id, standard_process_code, name, professional_category,
  structure_node_id, parent_process_id, sequence_no,
  planned_start, planned_end, actual_start, actual_finish,
  status,  -- not_started | ready | in_progress | finished | blocked | cancelled
  created_by, created_at
)
process_dependencies(id, process_id, depends_on_process_id, dependency_type)  -- finish_to_start 等
process_document_rules(
  id, standard_process_code, trigger, category_code, document_type,
  template_code, required_qty_per_location, offset_days, condition jsonb, active
)
process_instances? -- 不新建：工序实例即 construction_processes 行；模板用 standard_process_code 复用
```

> 决策：**不建 `process_templates` 单独表**，用 `standard_process_code` + 项目内复制的方式实现“模板→实例”，减少表数量；若 P2 实施中发现需要跨项目共享工序库，再抽 `process_library`（延后决策，见 19 章风险）。

### B.5 自动填充扩展（不改公式引擎）

在 `document_service.compute_autofill` 的 `AUTOFILL_SOURCES` 中**追加**（保持原有 11 个字段不变）：

| 来源键 | 取值 |
|---|---|
| `process.name` / `process.code` | 工序名称/编码 |
| `process.actual_start` / `actual_finish` | 工序实际起止 |
| `structure.path` | 部位全路径（如 “1#楼/2F/柱”） |
| `structure.attributes.*` | 楼层、轴线、区段 |
| `plan_item.due_date` | 计划日期（仅作建议，不作为施工日期） |
| `standard.clause_refs` | 依据条文编号（只读展示） |

**红线**：自动填充只能填“有确定来源”的字段；`check_date`/`检测结果`/`验收结论` 一律不得自动填充（见 15 章）。

### B.6 API

| 方法 | 路径 | 说明 |
|---|---|---|
| POST/GET | `/api/v1/projects/{id}/processes` | 工序实例 CRUD |
| POST | `/api/v1/processes/{id}:start` / `:finish` / `:block` | 状态推进，触发规则 |
| GET | `/api/v1/processes/{id}/documents` | 该工序应产生/已产生的资料 |
| GET/POST | `/api/v1/admin/process-rules` | 规则维护（system_admin/企业管理员） |
| GET | `/api/v1/projects/{id}/tasks` | 我的任务（按 owner/到期/状态） |

### B.7 异常处理

| 异常 | 处理 |
|---|---|
| 前置工序未完成即开始 | 409 `PROCESS_BLOCKED`，返回未完成的前置列表；允许 `force=true` 但必须 `reason` 并审计 |
| 规则匹配到 0 份资料 | 不报错，记录 `rule_no_match` 告警，供标准治理修正 |
| 同一部位重复触发同一规则 | 依赖唯一约束去重 |
| 模板版本已归档 | 使用当时的 `template_version_id` 快照；若从未生成，回退到最新 published 并提示 |
| 工序取消但资料已提交 | 资料保留，计划项标记 `waived(reason=process_cancelled)`，不删除 |

### B.8 自动化测试

- `test_v2_process_rules.py`：`on_start` 生成正确数量 / 幂等 / 前置阻塞 / force 需 reason / 规则无匹配不报错；
- `test_v2_autofill_process.py`：工序字段注入正确 / 检测结论不被填充 / 旧 11 字段行为不变（回归）。

### B.9 验收标准

1. 建立“主体结构-钢筋-柱”工序并绑定 1#楼 2F 柱，开始工序后自动出现 3 条资料任务，其中模板版本为当前 published；
2. 前置工序未完成时开始被拒绝，返回具体前置项；强制开始后审计日志含 reason；
3. 由工序任务创建的资料，自动填充工程名、单位工程、部位路径、工序名称，**检测结果与验收结论为空**；
4. 重复开始同一工序不产生重复任务。

---

## 9.3 闭环 C：资料关联 → 质量验收 → 完整性检查

### C.1 核心命题

资料不是孤立表格，而是**有业务关系的数据**。闭环 C 要回答：“这份检验批，依据了哪份材料报验、哪份试验报告、哪份隐蔽记录？缺了哪一份就不能验收？”

### C.2 关联类型体系（`document_relations.relation_code`）

| relation_code | 语义 | 方向 | 典型 |
|---|---|---|---|
| `basis` | A 是 B 的编制依据 | A→B | 标准条文/图纸会审 → 检验批 |
| `supports` | A 支撑 B 的结论 | A→B | 试验报告 → 检验批 |
| `summarizes` | A 汇总 B | A→B | 分部验收记录 → 检验批 |
| `attachment` | A 是 B 的附件 | A→B | 合格证 → 材料报验 |
| `prerequisite` | A 必须先于 B 完成 | A→B | 隐蔽验收 → 下道工序资料 |
| `corrects` | A 更正 B | A→B | 整改后资料 → 被整改资料 |
| `copy` | 复制关系（兼容旧值） | A→B | 现有行为 |

**必须新增 `required` 布尔**：`prerequisite`/`supports` 可为 required，缺失即阻断验收。

### C.3 流程图

```mermaid
flowchart TD
  C1[检验批资料] --> C2[建立关联<br/>basis/supports/attachment]
  C2 --> C3[自动发现缺失<br/>按标准规则应有关联]
  C3 --> C4{关联完整性}
  C4 -->|缺失| C5[生成缺项问题]
  C4 -->|齐全| C6[一致性检查]
  C6 --> C7{工程/部位/时间/关键字段一致?}
  C7 -->|冲突| C8[冲突提示+人工裁定]
  C7 -->|一致| C9[允许进入验收]
  C8 --> C10[整改记录]
  C10 --> C2
  C9 --> C11[验收结论<br/>合格/不合格]
  C11 --> C12[进入闭环 D 审核]
```

### C.4 完整性检查算法（关键）

```python
def check_completeness(project_id, scope) -> list[Gap]:
    # 1. 计划基准
    expected = plan_items(project_id, scope) - waived
    # 2. 实有资料（已通过审核或已生成）
    actual = documents(project_id, scope, plan_item_id in expected)
    # 3. 缺项：无资料 / 资料未通过
    gaps = [item for item in expected if not has_approved_document(item)]
    # 4. 关联缺失：按 standard_link_rules 检查 required 关联
    # 5. 一致性：部位路径、日期区间、工程名称、单位工程、关键数值
    # 6. 冗余：有资料但无计划项（计划外资料）→ 提示归类
```

**与现有 `quality_service` 的关系**：不替换，新增 `completeness_service`，复用 `QualityRun`/`QualityIssue` 作为问题载体（`scope='project'`, `rule_code` 扩展 `plan_missing`/`relation_missing`/`consistency_conflict`）。这样前端“质量检查”页可复用，无需两套问题列表。

### C.5 数据模型

```sql
-- 已有，扩展
document_relations(+relation_code, +required, +meta jsonb, +created_by)
-- 新增（P4）
inspection_batches(id, project_id, structure_node_id, subitem_code, batch_no,
                   quantity, unit, inspection_date, conclusion, conclusion_by, source_document_id)
material_records(id, project_id, material_code, material_name, batch_no, supplier,
                 arrival_date, certificate_no, recheck_required, recheck_result,
                 structure_node_id, source_document_id)
test_records(id, project_id, test_type, specimen_no, commissioned_at, reported_at,
             result, lab_name, structure_node_id, material_record_id, source_document_id)
acceptance_records(id, project_id, inspection_batch_id, acceptance_type,
                   conclusion, accepted_by, accepted_at, source_document_id)
```

**关键设计：`inspection_batches.source_document_id` / `material_records.source_document_id` / `test_records.source_document_id` 均指向 `documents.id`。** 即：业务实体是“结构化视图”，表格仍是资料的呈现形式——避免“同一事实存两份”。

### C.6 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/api/v1/documents/{id}/relations` | 建立/查询关联（`relation_code`, `target_id`, `required`） |
| DELETE | `/api/v1/documents/{id}/relations/{relation_id}` | 解除关联（记录审计） |
| GET | `/api/v1/projects/{id}/completeness` | 缺项/冲突汇总（scope: 分部/部位/专业） |
| GET | `/api/v1/projects/{id}/inspection-batches` | 检验批列表（按分项/部位） |
| POST | `/api/v1/inspection-batches/{id}:accept` | 形成验收结论（`conclusion`, `accepted_by`，需 reviewer+） |
| GET/POST | `/api/v1/projects/{id}/materials` | 材料进场/复验 |
| GET/POST | `/api/v1/projects/{id}/tests` | 试验委托/报告 |

### C.7 异常处理

| 异常 | 处理 |
|---|---|
| 关联到其他项目/租户的资料 | 404（不泄露存在性） |
| 自关联 / 循环前置 | 409 `RELATION_CYCLE` |
| 删除被 required 关联引用的资料 | 409，要求先解除或作废 |
| 一致性冲突 | 生成 `QualityIssue`，不阻断保存，阻断“验收通过” |
| 检验批无对应分项 | 400 `SUBITEM_REQUIRED` |
| 试验结果为不合格 | 允许记录，但计划项不得置 `approved`，需整改资料 |

### C.8 自动化测试

- `test_v2_document_relations.py`：7 种关系建立/查询/删除 / 跨租户 404 / 循环检测 / required 阻断验收；
- `test_v2_completeness.py`：缺项数量正确 / 豁免不计入 / 计划外资料提示 / 一致性冲突识别；
- `test_v2_acceptance_link.py`：检验批结论写入且与资料版本一致 / 无权限不可结论。

### C.9 验收标准

1. 一份检验批可挂 3 个支撑资料（原材报验、复试报告、隐蔽记录），页面可见关系图；
2. 移除必填支撑资料后，验收接口返回 409 并列出缺失项；
3. 完整性检查在 200 项计划的工程上 3 秒内返回，缺项数与人工核对一致；
4. 试验不合格时，对应计划项无法进入 `approved`。

---

## 9.4 闭环 D：审核 → 整改 → 归档 → 竣工交付

### D.1 流程图

```mermaid
flowchart TD
  D1[资料 completed] --> D2[提交审核]
  D2 --> D3[按业务角色生成审核任务]
  D3 --> D4[自检]
  D4 -->|退回| D5[整改]
  D4 -->|通过| D6[项目技术负责人审核]
  D6 -->|退回| D5
  D6 -->|通过| D7[监理验收]
  D7 -->|不合格| D5
  D7 -->|合格| D8[建设单位确认]
  D8 --> D9[签认记录]
  D9 --> D10[进入资料台账]
  D10 --> D11[完整性检查]
  D11 -->|缺项| D5
  D11 -->|齐全| D12[组卷]
  D12 --> D13[卷内目录]
  D13 --> D14[导出交付包]
  D14 --> D15[归档移交签收]
  D5 --> D2
```

### D.2 审核链配置

审核链不硬编码，用 `approval_flows`（P4，可延后）或简单配置表：

| 字段 | 说明 |
|---|---|
| `project_id` | 项目级配置 |
| `document_type` / `category_code` | 适用资料类型 |
| `steps` jsonb | `[{step:1, role:"self_check"}, {step:2, role:"project_review"}, {step:3, role:"supervisor"}, {step:4, role:"client_confirm"}]` |
| `required_steps` | 必过步骤数 |

**最小实现（P4 第一轮）**：固定四步（自检→项目审核→监理→建设确认），通过项目级配置决定“是否跳过监理/建设”。

### D.3 数据模型

```sql
-- 新增（P4）
approval_tasks(id, project_id, document_id, document_version_id, step_no, step_role,
               assignee_id, status, due_at, created_at, completed_at)
approval_records(id, task_id, decision, comment, decided_by, decided_at,
                 document_version_id, round)
signature_records(id, project_id, document_id, document_version_id, signer_id,
                  signer_role, signer_name, signed_at, signature_kind,
                  evidence jsonb, revoked_at, revoke_reason)
```

### D.4 签认的三种强度（**不得混淆**）

| 类型 | `signature_kind` | 含义 | 法律效力声明 |
|---|---|---|---|
| 业务确认 | `business_confirm` | 系统内记录“某人确认了某版本” | **不作为法定签章** |
| 手写签名图片 | `image_signature` | 上传签名图 | **不作为法定签章** |
| 电子签名/签章 | `electronic_signature` | 对接 CA/第三方签章服务 | 仅在对接合规 CA 且留存证据时方可声明，**v2.0 第一阶段不实现** |

UI 必须明示：`business_confirm` 显示“业务确认（非电子签章）”。

### D.5 API

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/documents/{id}:submit` | 提交审核（校验完整性/必填关联） |
| POST | `/api/v1/documents/{id}:withdraw` | 撤回（仅 submitted 且未接单） |
| GET | `/api/v1/approvals/tasks` | 我的审核任务 |
| POST | `/api/v1/approvals/tasks/{id}:decide` | 通过/退回（`decision`, `comment` 必填于退回） |
| GET | `/api/v1/documents/{id}/approvals` | 审核历史（按 round） |
| POST | `/api/v1/documents/{id}:sign` | 业务确认签认 |
| POST | `/api/v1/signatures/{id}:revoke` | 作废（不删除，留痕） |
| GET | `/api/v1/projects/{id}/ledger` | 台账（多维筛选） |
| POST | `/api/v1/projects/{id}/archive-volumes` | 组卷 |
| POST | `/api/v1/archive-volumes/{id}:export` | 导出交付包 |
| POST | `/api/v1/archive-volumes/{id}:handover` | 移交签收 |

### D.6 状态与并发

- 提交时锁定 `document_version_id`；审核期间资料可继续编辑但产生新版本，审核仍针对旧版本，通过后若版本已变则自动重新进入审核（`stale_review` 提示）。
- 审核任务用 `SELECT ... FOR UPDATE` 防并发双审。
- 签认不可编辑，只可 `revoke`（记录 `revoked_at`/`revoke_reason`）。

### D.7 异常处理

| 异常 | 处理 |
|---|---|
| 提交时缺必填关联 | 400，返回缺失清单 |
| 自审自签 | 403 `SELF_APPROVAL_FORBIDDEN`（`assignee_id == document.created_by` 且步骤要求他人） |
| 重复提交 | 幂等返回当前任务 |
| 审核中资料被改 | 通过时检测版本漂移 → 409/重新送审 |
| 组卷含未通过资料 | 400，列出清单（可 `force` 但需 owner + reason） |
| 移交后修改 | 403 只读（复用归档只读语义） |
| 签认后撤回审核 | 禁止，只能作废签认再重走 |

### D.8 自动化测试

- `test_v2_approval_flow.py`：四步链 / 退回整改重提 round+1 / 自审禁止 / 版本漂移 / 幂等提交；
- `test_v2_signature.py`：三种 kind / 作废留痕 / 无权限 403；
- `test_v2_archive.py`：组卷唯一档号 / 含未通过资料阻断 / 卷内目录顺序 / 移交后只读；
- `test_v2_ledger.py`：完成率口径与计划一致。

### D.9 验收标准

1. 一份资料走完“自检→项目审核→监理→建设确认”四步，每步有记录、意见、时间、操作人；
2. 退回后整改再提交，`round` 递增，历史意见不丢失；
3. 组卷生成唯一档号，卷内目录顺序可调并持久化；
4. 移交后资料不可编辑、不可删除，导出包含卷内目录与移交清单；
5. 台账完成率与 `plan summary` 完全一致（同一 SQL 口径）。

---

## 9.5 四条闭环的依赖关系

```mermaid
graph LR
  A[闭环A 工程→结构→计划] --> B[闭环B 工序→任务→编制]
  B --> C[闭环C 关联→验收→完整性]
  C --> D[闭环D 审核→归档→交付]
  A -.->|计划项是所有后续的基准| C
  B -.->|工序规则决定资料集合| C
```

**结论：A 是地基，B 是心脏，C 是质量，D 是出口。任何一条缺失，产品都只能停留在“资料编辑器”。**
