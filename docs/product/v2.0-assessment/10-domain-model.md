# 10 · v2.0 领域模型

> 目标：把“资料”从模板实例升级为**工程业务事实**。模型遵循三条约束：① 复用 v1.6.0 已有表，不重建；② 一个业务事实只存一处（避免双写）；③ 所有对象可追溯到工程、部位、工序、版本与操作人。

## 10.1 限界上下文（Bounded Context）

```mermaid
graph TB
  subgraph BC1[身份与租户]
    U[User] --- O[Organization]
    O --- M[OrganizationMember]
  end
  subgraph BC2[工程与标准]
    P[Project] --- S[ProjectStructureNode]
    P --- STD[StandardSet]
    STD --- SV[StandardVersion]
  end
  subgraph BC3[施工过程]
    PR[ConstructionProcess] --- S
    PR --- DEP[ProcessDependency]
    RULE[ProcessDocumentRule] --- PR
  end
  subgraph BC4[资料]
    PLAN[DocumentPlan] --- PI[DocumentPlanItem]
    PI --- DOC[Document]
    DOC --- DV[DocumentVersion]
    DOC --- DR[DocumentRelation]
    TPL[TemplateVersion] --- DOC
  end
  subgraph BC5[验收]
    IB[InspectionBatch] --- DOC
    MR[MaterialRecord] --- DOC
    TR[TestRecord] --- DOC
    AR[AcceptanceRecord] --- IB
  end
  subgraph BC6[协同与归档]
    AT[ApprovalTask] --- DOC
    AR2[ApprovalRecord] --- AT
    SIG[SignatureRecord] --- DOC
    AV[ArchiveVolume] --- AI[ArchiveItem]
    AI --- DOC
  end
  BC2 --> BC3 --> BC4 --> BC5 --> BC6
  BC1 --- BC2
```

## 10.2 核心聚合（Aggregate）与不变量

| 聚合根 | 包含 | 不变量 |
|---|---|---|
| **Project** | ProjectStructureNode（树）、ProjectMember、StandardSet 引用 | 项目编号全局唯一；归档项目只读；结构节点父级必须同项目 |
| **StandardSet** | StandardVersion 列表、适用性范围 | 同一 `(region, professional, engineering_type)` 同时只允许一个 `active` 版本集 |
| **ConstructionProcess** | ProcessDependency、ProcessDocumentRule 引用 | 依赖不得成环；工序必须绑定结构节点；已完成工序不可回退（只能作废重开） |
| **DocumentPlan** | DocumentPlanItem、PlanChangeLog | 一个项目同一时刻只有一个 `active` 计划版本；计划项唯一 `(plan, category, node, process)` |
| **Document** | DocumentData、DocumentVersion、DocumentRelation、ApprovalTask | 版本号单调递增；审核中版本锁定；已归档不可改；关联不得跨租户 |
| **InspectionBatch** | AcceptanceRecord | 必须有分项与部位；结论只能由 reviewer+ 写入；一个检验批对应一份源资料版本 |
| **ArchiveVolume** | ArchiveItem | 档号唯一；卷内项顺序唯一；移交后整体只读 |

## 10.3 任务书要求的 10 组关系（逐条定义）

### 1. 工程 ↔ 工程结构
`projects.id = project_structure_nodes.project_id`（1:N，自引用树）。根节点 `node_type='unit'`（单位工程），向下 `branch`（分部）→ `subitem`（分项）→ `inspection_batch`（检验批）；`location` 为**独立的部位子树**，与“分部分项”正交。
> 不使用遗留表 `project_units`。

### 2. 工程结构 ↔ 施工部位
**同一张表，不同子树 + 受控类型**。`node_type='location'` 的子树表达楼栋/楼层/区段/变形缝（`attributes` 存 `{building, floor, axis, zone}`）。资料通过 `documents.structure_node_id` 指向**部位节点**或**分项节点**，二者需在 `plan_items` 上组合。

### 3. 工序 ↔ 施工部位
`construction_processes.structure_node_id → project_structure_nodes.id`（必须 `node_type IN ('location','subitem','inspection_batch')`）。一个工序绑定一个部位；同一部位可有多个工序。

### 4. 工序 ↔ 资料规则
`process_document_rules.standard_process_code` 关联工序模板编码（非实例）；实例化时按 `(project, process_instance)` 生成计划项。规则是**配置数据**，不是代码分支。

### 5. 资料计划 ↔ 资料实例
`document_plan_items.id = documents.plan_item_id`（1:1 或 1:N，取决于 `required_qty`）。允许“计划项无资料”（待做）与“资料无计划项”（计划外，需归类），但**不允许同一计划项下超过 `required_qty` 份已通过资料**。

### 6. 资料 ↔ 模板版本
`documents.template_version_id → template_versions.id`（不可变）。模板升级**不改变**历史资料，只能通过 `DocumentMigration` 显式迁移，并保留旧版本数据。`documents.template_id` 仅作冗余查询字段。

### 7. 资料之间的业务关联
`document_relations(from_document_id, to_document_id, relation_code, required, meta)`。7 种关系见 09.3。**同一对资料同一关系只允许一条**（唯一索引）。

### 8. 资料版本 ↔ 审核记录
`approval_records.document_version_id` 精确锚定被审核的版本；`approval_tasks.document_version_id` 为送审版本。版本漂移时任务标记 `stale`，不得直接通过。

### 9. 资料 ↔ 附件
`document_attachments.document_id`（已有）。v2 增加 `attachment_kind`（`certificate`/`test_report`/`photo`/`drawing`/`other`）与 `material_record_id`/`test_record_id` 可空外键，使附件可被业务实体引用而无需复制文件。

### 10. 资料 ↔ 归档卷宗
`archive_items(volume_id, document_id, document_version_id, order_no, archive_code)`。归档锁定的是**版本**，不是资料当前态；同一资料可进入多个卷（如正本/副本），以 `archive_code` 区分。

## 10.4 领域对象清单与职责

| 对象 | 类型 | 新增/复用 | 职责 |
|---|---|---|---|
| Project | 实体 | 复用+扩列 | 工程主数据 |
| ProjectStructureNode | 实体 | 复用+扩列 | 结构树与部位 |
| Standard / StandardVersion | 实体 | 新增 | 标准与版本 |
| StandardApplicability | 值对象表 | 新增 | 地区×专业×工程类型适用性 |
| StandardSet | 聚合 | 新增 | 标准包（工程选用的标准集合） |
| Template / TemplateVersion | 实体 | 复用 | 表格模板与版本 |
| DocumentCategory | 实体 | 复用+扩列 | 目录节点（承载必填数量/模板/条文） |
| ConstructionProcess | 实体 | 新增 | 工序实例 |
| ProcessDependency | 实体 | 新增 | 工序依赖 |
| ProcessDocumentRule | 配置实体 | 新增 | 工序→资料规则 |
| DocumentPlan / DocumentPlanItem | 聚合 | 新增 | 资料计划 |
| PlanChangeLog | 事件记录 | 新增 | 计划变更留痕 |
| Document | 聚合根 | 复用+扩列 | 资料实例 |
| DocumentVersion | 实体 | 复用 | 版本快照 |
| DocumentRelation | 实体 | 复用+扩列 | 业务关联 |
| InspectionBatch | 实体 | 新增 | 检验批 |
| MaterialRecord | 实体 | 新增 | 材料进场/复验 |
| TestRecord | 实体 | 新增 | 试验检测 |
| AcceptanceRecord | 实体 | 新增 | 验收结论 |
| ApprovalTask / ApprovalRecord | 实体 | 新增 | 审核任务与意见 |
| SignatureRecord | 实体 | 新增 | 签认记录 |
| ArchiveVolume / ArchiveItem | 聚合 | 新增 | 组卷与卷内项 |
| Attachment | 实体 | 复用+扩列 | 附件 |

## 10.5 值对象与枚举

| 值对象 | 取值 | 说明 |
|---|---|---|
| `NodeType` | `unit, branch, subitem, inspection_batch, location, zone, system` | 受控；旧数据非法值保留并标记 `legacy` |
| `DocumentStatus` | `draft, editing, completed, reviewing, approved, archived` | 扩展 3 个 |
| `WorkflowState` | `none, submitted, reviewing, approved, returned, withdrawn` | 启用预留字段 |
| `PlanItemStatus` | `pending, ready, in_progress, submitted, approved, waived, cancelled` | — |
| `RelationCode` | `basis, supports, summarizes, attachment, prerequisite, corrects, copy` | — |
| `ProcessStatus` | `not_started, ready, in_progress, finished, blocked, cancelled` | — |
| `SignatureKind` | `business_confirm, image_signature, electronic_signature` | 法律效力分级 |
| `BusinessRole` | `compiler, self_checker, project_reviewer, supervisor, client_rep, archivist` | 与通用 role 正交 |

## 10.6 材料/试验/检验批为什么是“实体”而不是“模板”

若只做模板，同一份混凝土试块报告无法回答“它属于哪个检验批、哪个部位、哪批材料”。因此：

- `inspection_batches` / `material_records` / `test_records` 保存**结构化关键字段**（编号、部位、日期、结论、关联批次）；
- `source_document_id` 指向资料，资料保存**完整表格与签认**；
- 二者通过 `plan_item_id` 与 `structure_node_id` 对齐。

这样既不重复存储（表格只在资料里），又能查询与校验（结构化字段在实体里）。**这是“表格 + 结构化”双模设计，不是双写。**

## 10.7 领域事件（用于解耦与审计）

| 事件 | 触发 | 消费者 |
|---|---|---|
| `StandardSetApplied` | 工程选定标准包 | 计划生成、目录初始化 |
| `StructureNodeChanged` | 结构增删改 | 计划增量同步、完整性标记失效 |
| `ProcessStarted/Finished` | 工序状态变更 | 资料任务生成 |
| `PlanGenerated/PlanItemChanged` | 计划 | 工作台待办、通知 |
| `DocumentSubmitted/Returned/Approved` | 审核 | 台账、通知、审计 |
| `DocumentArchived` | 归档 | 组卷候选、只读锁定 |
| `VolumeHandedOver` | 移交 | 只读锁定、档案编号 |

实现建议：**第一轮用同步函数调用（`services/*_service` 内显式调用），不引入消息队列**；事件表仅用于审计留痕（`audit_logs` 已有能力）。避免为“事件驱动”而引入运维复杂度。
