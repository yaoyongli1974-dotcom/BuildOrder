# 11 · 数据库 ER 设计

> 原则：**扩展现有表优先，新增表按阶段**；所有新表必须带 `project_id`（或可推导）与租户隔离路径；所有迁移必须可回滚（Alembic `downgrade` 真实实现）。

## 11.1 现状盘点（51 张表）

| 域 | 表 |
|---|---|
| 身份/组织 | `users`、`refresh_tokens`、`organizations`、`organization_members`、`quota_policies`、`usage_metrics` |
| 工程 | `projects`、`project_members`、`project_units`（遗留）、`project_structure_nodes` |
| 模板/审核 | `templates`、`template_versions`、`template_reviews`、`review_steps`、`review_comments` |
| 资料 | `documents`、`document_data`、`document_versions`、`document_categories`、`document_relations`、`document_migrations`、`document_attachments` |
| 产品/质量 | `catalog_templates`、`project_catalogs`、`quality_runs`、`quality_issues`、`generation_jobs`、`generation_job_items`、`export_batches`、`export_jobs`、`onboarding_states`、`ai_suggestions`、`migration_jobs`、`migration_job_items`、`storage_integrity_reports` |
| 商业 | `plans`、`subscriptions`、`subscription_events`、`orders`、`order_items`、`payments`、`refunds`、`payment_webhook_events`、`commerce_ledger` |
| AI 治理 | `standard_clauses`、`ai_price_versions`、`ai_calls`、`ai_budgets`、`reconciliation_runs`、`reconciliation_findings` |
| 审计 | `audit_logs` |

**不新增、不删除任何现有表**；`project_units` 保留不动（标记遗留）。

## 11.2 目标 ER（核心部分）

```mermaid
erDiagram
  ORGANIZATIONS ||--o{ USERS : "member_of"
  ORGANIZATIONS ||--o{ PROJECTS : owns
  PROJECTS ||--o{ PROJECT_STRUCTURE_NODES : has
  PROJECT_STRUCTURE_NODES ||--o{ PROJECT_STRUCTURE_NODES : parent
  PROJECTS }o--|| STANDARD_SETS : uses
  STANDARD_SETS ||--o{ STANDARD_SET_MEMBERS : contains
  STANDARD_VERSIONS ||--o{ STANDARD_SET_MEMBERS : in
  STANDARDS ||--o{ STANDARD_VERSIONS : versions
  STANDARD_VERSIONS ||--o{ STANDARD_APPLICABILITY : applies

  PROJECT_STRUCTURE_NODES ||--o{ CONSTRUCTION_PROCESSES : at
  CONSTRUCTION_PROCESSES ||--o{ PROCESS_DEPENDENCIES : depends
  PROCESS_DOCUMENT_RULES }o--|| DOCUMENT_CATEGORIES : targets
  PROCESS_DOCUMENT_RULES }o--|| TEMPLATES : uses

  PROJECTS ||--o{ DOCUMENT_PLANS : has
  DOCUMENT_PLANS ||--o{ DOCUMENT_PLAN_ITEMS : contains
  DOCUMENT_PLAN_ITEMS ||--o{ DOCUMENTS : produces
  DOCUMENT_PLAN_ITEMS }o--|| DOCUMENT_CATEGORIES : category
  DOCUMENT_PLANS ||--o{ PLAN_CHANGE_LOGS : logs

  DOCUMENTS }o--|| TEMPLATE_VERSIONS : uses
  DOCUMENTS ||--o{ DOCUMENT_VERSIONS : versions
  DOCUMENTS ||--o{ DOCUMENT_RELATIONS : from
  DOCUMENTS ||--o{ DOCUMENT_ATTACHMENTS : has

  DOCUMENTS ||--o| INSPECTION_BATCHES : source
  DOCUMENTS ||--o| MATERIAL_RECORDS : source
  DOCUMENTS ||--o| TEST_RECORDS : source
  INSPECTION_BATCHES ||--o{ ACCEPTANCE_RECORDS : accepted
  MATERIAL_RECORDS ||--o{ TEST_RECORDS : recheck

  DOCUMENTS ||--o{ APPROVAL_TASKS : review
  APPROVAL_TASKS ||--o{ APPROVAL_RECORDS : records
  DOCUMENTS ||--o{ SIGNATURE_RECORDS : signed

  ARCHIVE_VOLUMES ||--o{ ARCHIVE_ITEMS : contains
  ARCHIVE_ITEMS }o--|| DOCUMENTS : includes
```

## 11.3 扩展列（兼容式迁移，全部 nullable 或有默认值）

### `projects`

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `region_code` | `varchar(32)` NULL | NULL | 行政区划或标准地区码（如 `610000`） |
| `professional_category` | `varchar(64)` NULL | NULL | 土建/安装/装饰/市政… |
| `standard_set_id` | `varchar(36)` NULL FK | NULL | 选用的标准包 |

### `project_structure_nodes`

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `node_type` | 保持 `varchar(32)` | 现有值 | **应用层受控**，不改成 DB enum（避免破坏旧数据） |
| `path` | `varchar(512)` NULL | NULL | 物化路径 `/<root>/<child>/<leaf>`，用于子树查询 |
| `attributes` | `jsonb` NULL | NULL | `{building, floor, axis, zone, area}` |
| `archived` | `boolean` | `false` | 软删（被资料引用的节点不可硬删） |

索引：`ix_structure_project_path(project_id, path)`、保留 `ix_structure_project_parent`。

### `documents`

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `plan_item_id` | `varchar(36)` NULL FK | NULL | 来自计划项 |
| `stage` | `varchar(32)` NULL | NULL | 施工阶段（地基/主体/装饰/竣工） |
| `doc_date` | `date` NULL | NULL | 资料业务日期（人工填写，不自动生成） |
| `workflow_state` | 已有 | `none` | 启用 |
| `stale_review` | `boolean` | `false` | 审核期间版本漂移标记 |

索引：`ix_documents_project_status(project_id, status)`（已有类似）、`ix_documents_plan_item(plan_item_id)`。

### `document_categories`

| 列 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `catalog_node_code` | `varchar(64)` NULL | NULL | 对应标准目录节点编码 |
| `required_qty` | `integer` NULL | NULL | 每个部位应做份数；NULL=不参与计划 |
| `template_code` | `varchar(64)` NULL | NULL | 默认模板编码 |
| `standard_clause_refs` | `jsonb` NULL | NULL | 依据条文编号列表 |
| `node_kind` | `varchar(32)` NULL | NULL | `category`/`record`/`inspection`/`material`/`test` |

唯一：`uq_category_project_code(project_id, code)`（若现有不唯一需先检数据）。

### `templates`

| 列 | 类型 | 说明 |
|---|---|---|
| `standard_id` | `varchar(36)` NULL FK | 关联标准；保留 `standard_code` 文本兼容旧数据 |

### `document_relations`

| 列 | 类型 | 说明 |
|---|---|---|
| `relation_code` | `varchar(32)` NULL | 新语义；旧数据 `relation_type='copy'` → 回填 `relation_code='copy'` |
| `required` | `boolean` | 默认 `false` |
| `meta` | `jsonb` NULL | 扩展 |
| `created_by` | `varchar(36)` NULL | —

唯一：`uq_relation(from_document_id, to_document_id, relation_code)`。

### `catalog_templates`

| 列 | 类型 | 说明 |
|---|---|---|
| `standard_id` | `varchar(36)` NULL | 目录模板所属标准 |
| `region_code` | `varchar(32)` NULL | 地区 |
| `professional_category` | `varchar(64)` NULL | 专业 |

### `project_members`

| 列 | 类型 | 说明 |
|---|---|---|
| `business_role` | `varchar(32)` NULL | `compiler/self_checker/project_reviewer/supervisor/client_rep/archivist` |

## 11.4 新增表 DDL（按阶段）

| 阶段 | 新增表 | 数量 |
|---|---|---|
| P1 | `standards`、`standard_versions`、`standard_applicability`、`standard_sets`、`standard_set_members` | 5 |
| P2 | `construction_processes`、`process_dependencies`、`process_document_rules`、`document_plans`、`document_plan_items`、`plan_change_logs` | 6 |
| P4 | `inspection_batches`、`material_records`、`test_records`、`acceptance_records`、`approval_tasks`、`approval_records`、`signature_records` | 7 |
| P5 | `archive_volumes`、`archive_items` | 2 |
| **合计** | | **20** |

### P1 · 标准体系

```sql
CREATE TABLE standards (
  id varchar(36) PRIMARY KEY,
  code varchar(64) NOT NULL,              -- 如 DB 61/T 5121-2025
  name varchar(255) NOT NULL,
  issuer varchar(255),                    -- 发布主体（待核实则 NULL）
  category varchar(64),                   -- 国标/行标/地标/团标
  status varchar(32) NOT NULL DEFAULT 'draft',  -- draft|active|superseded|withdrawn
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_standard_code UNIQUE (code)
);

CREATE TABLE standard_versions (
  id varchar(36) PRIMARY KEY,
  standard_id varchar(36) NOT NULL REFERENCES standards(id) ON DELETE RESTRICT,
  version varchar(64) NOT NULL,
  publish_date date,
  effective_date date,
  expiry_date date,
  scope text,                             -- 适用范围（原文摘录，注明来源）
  source_url varchar(512),
  verification_state varchar(24) NOT NULL DEFAULT 'unverified', -- unverified|partial|verified
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_standard_version UNIQUE (standard_id, version)
);

CREATE TABLE standard_applicability (
  id varchar(36) PRIMARY KEY,
  standard_version_id varchar(36) NOT NULL REFERENCES standard_versions(id) ON DELETE CASCADE,
  region_code varchar(32),
  professional_category varchar(64),
  engineering_type varchar(64),
  CONSTRAINT uq_applicability UNIQUE (standard_version_id, region_code, professional_category, engineering_type)
);

CREATE TABLE standard_sets (
  id varchar(36) PRIMARY KEY,
  code varchar(64) NOT NULL,
  name varchar(255) NOT NULL,
  region_code varchar(32),
  professional_category varchar(64),
  engineering_type varchar(64),
  status varchar(24) NOT NULL DEFAULT 'draft',  -- draft|active|archived
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_standard_set UNIQUE (code, region_code, professional_category)
);

CREATE TABLE standard_set_members (
  set_id varchar(36) NOT NULL REFERENCES standard_sets(id) ON DELETE CASCADE,
  standard_version_id varchar(36) NOT NULL REFERENCES standard_versions(id) ON DELETE RESTRICT,
  role varchar(32) NOT NULL DEFAULT 'primary',   -- primary|reference
  PRIMARY KEY (set_id, standard_version_id)
);
```

### P2 · 工序与计划

```sql
CREATE TABLE construction_processes (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  standard_process_code varchar(64),
  name varchar(255) NOT NULL,
  professional_category varchar(64),
  structure_node_id varchar(36) NOT NULL REFERENCES project_structure_nodes(id) ON DELETE RESTRICT,
  parent_process_id varchar(36) REFERENCES construction_processes(id) ON DELETE SET NULL,
  sequence_no integer,
  planned_start date, planned_end date,
  actual_start date, actual_finish date,
  status varchar(24) NOT NULL DEFAULT 'not_started',
  created_by varchar(36), created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_process_project_node ON construction_processes(project_id, structure_node_id);
CREATE INDEX ix_process_project_status ON construction_processes(project_id, status);

CREATE TABLE process_dependencies (
  id varchar(36) PRIMARY KEY,
  process_id varchar(36) NOT NULL REFERENCES construction_processes(id) ON DELETE CASCADE,
  depends_on_process_id varchar(36) NOT NULL REFERENCES construction_processes(id) ON DELETE CASCADE,
  dependency_type varchar(24) NOT NULL DEFAULT 'finish_to_start',
  CONSTRAINT uq_process_dep UNIQUE (process_id, depends_on_process_id),
  CONSTRAINT ck_process_dep_not_self CHECK (process_id <> depends_on_process_id)
);

CREATE TABLE process_document_rules (
  id varchar(36) PRIMARY KEY,
  standard_process_code varchar(64) NOT NULL,
  trigger varchar(24) NOT NULL,           -- before_start|on_start|on_finish|before_inspection
  category_code varchar(64) NOT NULL,
  document_type varchar(32) NOT NULL,
  template_code varchar(64),
  required_qty_per_location integer NOT NULL DEFAULT 1,
  offset_days integer NOT NULL DEFAULT 0,
  condition jsonb,
  active boolean NOT NULL DEFAULT true,
  CONSTRAINT uq_rule UNIQUE (standard_process_code, trigger, category_code, document_type)
);

CREATE TABLE document_plans (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  standard_set_id varchar(36) REFERENCES standard_sets(id) ON DELETE SET NULL,
  version integer NOT NULL DEFAULT 1,
  status varchar(24) NOT NULL DEFAULT 'active',  -- active|superseded|archived
  generated_by varchar(36),
  generated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_plan_active ON document_plans(project_id) WHERE status = 'active';

CREATE TABLE document_plan_items (
  id varchar(36) PRIMARY KEY,
  plan_id varchar(36) NOT NULL REFERENCES document_plans(id) ON DELETE CASCADE,
  category_id varchar(36) NOT NULL REFERENCES document_categories(id) ON DELETE RESTRICT,
  structure_node_id varchar(36) NOT NULL REFERENCES project_structure_nodes(id) ON DELETE RESTRICT,
  process_id varchar(36) REFERENCES construction_processes(id) ON DELETE SET NULL,
  template_id varchar(36) REFERENCES templates(id) ON DELETE SET NULL,
  required_qty integer NOT NULL DEFAULT 1,
  due_date date,
  owner_id varchar(36) REFERENCES users(id) ON DELETE SET NULL,
  status varchar(24) NOT NULL DEFAULT 'pending',
  source varchar(24) NOT NULL DEFAULT 'standard',  -- standard|process_rule|manual
  rule_code varchar(64),
  waived_reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_plan_item UNIQUE (plan_id, category_id, structure_node_id, process_id)
);
CREATE INDEX ix_plan_item_status ON document_plan_items(plan_id, status);
CREATE INDEX ix_plan_item_owner ON document_plan_items(owner_id, due_date);

CREATE TABLE plan_change_logs (
  id varchar(36) PRIMARY KEY,
  plan_item_id varchar(36) NOT NULL REFERENCES document_plan_items(id) ON DELETE CASCADE,
  change_type varchar(24) NOT NULL,
  before jsonb, after jsonb,
  reason text NOT NULL,
  operator_id varchar(36),
  created_at timestamptz NOT NULL DEFAULT now()
);
```

> 注意：`uq_plan_item` 含 `process_id`，而 PostgreSQL 中 `NULL` 不参与唯一比较。为保证“无工序的计划项”也去重，需额外使用 `COALESCE(process_id, '')` 生成列或部分唯一索引：
> `CREATE UNIQUE INDEX uq_plan_item_noprocess ON document_plan_items(plan_id, category_id, structure_node_id) WHERE process_id IS NULL;`

### P4 · 验收、审核、签认

```sql
CREATE TABLE inspection_batches (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  structure_node_id varchar(36) NOT NULL REFERENCES project_structure_nodes(id) ON DELETE RESTRICT,
  subitem_code varchar(64),
  batch_no varchar(64) NOT NULL,
  quantity numeric(14,3), unit varchar(16),
  inspection_date date,
  conclusion varchar(24),                -- pass|fail|pending
  conclusion_by varchar(36), concluded_at timestamptz,
  source_document_id varchar(36) REFERENCES documents(id) ON DELETE SET NULL,
  CONSTRAINT uq_batch_no UNIQUE (project_id, batch_no)
);

CREATE TABLE material_records (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  material_code varchar(64), material_name varchar(255) NOT NULL,
  batch_no varchar(64), supplier varchar(255), certificate_no varchar(64),
  arrival_date date,
  recheck_required boolean NOT NULL DEFAULT false,
  recheck_result varchar(24),
  structure_node_id varchar(36) REFERENCES project_structure_nodes(id) ON DELETE SET NULL,
  source_document_id varchar(36) REFERENCES documents(id) ON DELETE SET NULL
);

CREATE TABLE test_records (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  test_type varchar(64) NOT NULL,
  specimen_no varchar(64), commissioned_at date, reported_at date,
  result varchar(24),                    -- qualified|unqualified|pending
  lab_name varchar(255),
  structure_node_id varchar(36) REFERENCES project_structure_nodes(id) ON DELETE SET NULL,
  material_record_id varchar(36) REFERENCES material_records(id) ON DELETE SET NULL,
  source_document_id varchar(36) REFERENCES documents(id) ON DELETE SET NULL
);

CREATE TABLE acceptance_records (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  inspection_batch_id varchar(36) NOT NULL REFERENCES inspection_batches(id) ON DELETE CASCADE,
  acceptance_type varchar(32) NOT NULL,  -- self|supervisor|client|archive
  conclusion varchar(24) NOT NULL,
  accepted_by varchar(36), accepted_at timestamptz,
  source_document_id varchar(36) REFERENCES documents(id) ON DELETE SET NULL
);

CREATE TABLE approval_tasks (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  document_id varchar(36) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  document_version_id varchar(36) REFERENCES document_versions(id) ON DELETE SET NULL,
  step_no integer NOT NULL,
  step_role varchar(32) NOT NULL,
  assignee_id varchar(36) REFERENCES users(id) ON DELETE SET NULL,
  status varchar(24) NOT NULL DEFAULT 'pending',
  due_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz
);
CREATE INDEX ix_approval_assignee ON approval_tasks(assignee_id, status);
CREATE INDEX ix_approval_doc ON approval_tasks(document_id, step_no);

CREATE TABLE approval_records (
  id varchar(36) PRIMARY KEY,
  task_id varchar(36) NOT NULL REFERENCES approval_tasks(id) ON DELETE CASCADE,
  decision varchar(24) NOT NULL,         -- approved|returned
  comment text,
  decided_by varchar(36), decided_at timestamptz NOT NULL DEFAULT now(),
  document_version_id varchar(36),
  round integer NOT NULL DEFAULT 1
);

CREATE TABLE signature_records (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  document_id varchar(36) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  document_version_id varchar(36) NOT NULL REFERENCES document_versions(id) ON DELETE RESTRICT,
  signer_id varchar(36), signer_role varchar(32), signer_name varchar(128),
  signed_at timestamptz NOT NULL DEFAULT now(),
  signature_kind varchar(24) NOT NULL DEFAULT 'business_confirm',
  evidence jsonb,
  revoked_at timestamptz, revoke_reason text
);
```

### P5 · 组卷

```sql
CREATE TABLE archive_volumes (
  id varchar(36) PRIMARY KEY,
  project_id varchar(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  volume_no varchar(64) NOT NULL,
  title varchar(255) NOT NULL,
  category varchar(64),
  status varchar(24) NOT NULL DEFAULT 'draft',  -- draft|locked|handed_over
  handover_to varchar(255), handover_at timestamptz, handover_evidence jsonb,
  created_by varchar(36), created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_volume_no UNIQUE (project_id, volume_no)
);

CREATE TABLE archive_items (
  id varchar(36) PRIMARY KEY,
  volume_id varchar(36) NOT NULL REFERENCES archive_volumes(id) ON DELETE CASCADE,
  document_id varchar(36) NOT NULL REFERENCES documents(id) ON DELETE RESTRICT,
  document_version_id varchar(36) REFERENCES document_versions(id) ON DELETE SET NULL,
  order_no integer NOT NULL,
  archive_code varchar(64),
  CONSTRAINT uq_archive_item UNIQUE (volume_id, document_id, archive_code)
);
```

## 11.5 租户隔离策略

| 层 | 机制 |
|---|---|
| 表结构 | 新表均含 `project_id`（除 `standards`/`standard_*`/`process_document_rules` 等平台级配置表） |
| 查询 | 所有项目域查询必须经 `permission.check_project_access` → 得到 `project_id` 后再查 |
| 冗余 | 高频查询表（`documents`、`plan_items`）保留 `project_id` 直连，避免多跳 |
| 平台级表 | `standards`、`standard_sets`、`process_document_rules`、`catalog_templates` 为全局可读，写权限限 `system_admin` |
| 防越权 | 关联/引用接口（如 `documents/{id}/relations`）必须校验**两端资料同项目**；`template_id` 引用必须校验可见性（复用现有逻辑） |

**不引入 PostgreSQL RLS**（第一轮）：现有代码是应用层校验，引入 RLS 会改变连接与会话模型，风险大于收益；在 `19-risk-and-compliance.md` 记录为后续增强项。

## 11.6 索引设计

| 场景 | 索引 |
|---|---|
| 计划项按项目/状态/负责人 | `ix_plan_item_status`、`ix_plan_item_owner` |
| 资料按项目/状态 | 复用现有 `ix_documents_project`（若无则新增 `(project_id, status)`） |
| 结构子树查询 | `ix_structure_project_path` |
| 审核待办 | `ix_approval_assignee(assignee_id, status)` |
| 关联查询 | `uq_relation` + `ix_relation_to(to_document_id)` |
| 台账多维 | 建议物化视图 `mv_project_ledger`（P5），或按需聚合查询 + 缓存 |

## 11.7 历史数据兼容策略（与 16 章一致）

1. **只加列不删列**：所有扩展列 nullable 或带默认值，旧行语义不变。
2. **`documents.status` 旧值保留**：`draft/editing/completed/archived` 继续有效；新值 `reviewing/approved` 仅新流程产生。
3. **`document_relations.relation_type` 保留**，新增 `relation_code` 并回填 `copy`。
4. **`project_structure_nodes.node_type` 保持字符串**，非法值标记 `legacy` 不清洗。
5. **`project_units` 不迁移不删除**，仅在新代码中不引用。
6. **迁移脚本必须带 `downgrade`**，且 `downgrade` 只删新增列/表，不动旧数据。
7. **每个迁移附带校验 SQL**（行数、NULL 比例、外键孤儿数），见 16.4。

## 11.8 状态字段总表

| 表 | 字段 | 取值 |
|---|---|---|
| `projects` | `status` | `active` / `archived`（已有） |
| `project_structure_nodes` | `node_type` | `unit/branch/subitem/inspection_batch/location/zone/system/legacy` |
| `documents` | `status` | `draft/editing/completed/reviewing/approved/archived` |
| `documents` | `workflow_state` | `none/submitted/reviewing/approved/returned/withdrawn` |
| `document_plan_items` | `status` | `pending/ready/in_progress/submitted/approved/waived/cancelled` |
| `construction_processes` | `status` | `not_started/ready/in_progress/finished/blocked/cancelled` |
| `approval_tasks` | `status` | `pending/in_progress/approved/returned/cancelled` |
| `archive_volumes` | `status` | `draft/locked/handed_over` |
| `standards` | `status` | `draft/active/superseded/withdrawn` |
