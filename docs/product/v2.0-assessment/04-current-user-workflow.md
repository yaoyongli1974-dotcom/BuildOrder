# 04 · 当前系统真实用户操作流程

> 以“一个施工单位的资料员”为目标用户，逐屏走一遍 v1.6.0。**只记录代码支持的操作**，不以按钮文案推断能力。断点用 ⛔ 标记。

## 4.1 当前系统架构（按代码实际）

```mermaid
graph TB
  subgraph 浏览器
    A[React 18 + AntD 5<br/>28 pages / 11.5k LOC]
    A1[Sheet 表格编辑器]
    A2[公式/规则执行结果渲染]
  end
  subgraph API["/api/v1"]
    B[FastAPI routers]
    B1[auth / organizations / projects]
    B2[templates / reviews]
    B3[documents / attachments / exports]
    B4[product: catalog, quality, generation, workbench]
    B5[commerce / billing / ai / ops]
  end
  subgraph 服务层
    C1[auth_service / organization_service / permission]
    C2[template_service / review_service]
    C3[document_service / formula_service / rule_service]
    C4[catalog_service / generation_service / quality_service / workbench_service]
    C5[commerce_service / financial_audit / ai_service / ai_billing_service]
  end
  subgraph 数据
    D[(PostgreSQL / SQLite<br/>51 张表)]
    D2[对象存储 local / S3]
  end
  A --> B --> C1 & C2 & C3 & C4 & C5 --> D
  C3 --> D2
```

代码事实：`backend/app` 16,858 行；`frontend/src` 11,557 行；51 张表（`__tablename__` 统计）；9 个 Alembic revision，head `a1b2c3d4e5f9`。

## 4.2 真实可走通的路径（9 屏停）

```mermaid
flowchart TD
  S1[注册/登录<br/>/login /register] --> S2[创建工作台<br/>/]
  S2 --> S3[创建工程项目<br/>/projects/new]
  S3 --> S4[工程结构树<br/>/projects/:id/structure]
  S4 --> S5{想有资料目录?}
  S5 -->|平台管理员先建目录模板| S6[资料目录<br/>/catalogs]
  S6 --> S7[项目应用目录<br/>/projects/:id/categories]
  S5 -->|直接建| S7
  S7 --> ⛔1[⛔ 无资料计划<br/>目录≠任务]
  ⛔1 --> S8[手动新建资料<br/>选模板+选目录+选结构节点]
  S8 --> S9[表格编辑/公式/校验<br/>/documents/:id/edit]
  S9 --> S10[保存 → 版本 v2/v3<br/>/documents/:id/versions]
  S10 --> S11[质量检查<br/>/projects/:id/quality]
  S11 --> ⛔2[⛔ 无资料审核<br/>/reviews 只审核模板]
  ⛔2 --> S12[批量导出 zip<br/>/projects/:id/batches]
  S12 --> ⛔3[⛔ 无组卷/无卷内目录/无移交]
  S13[成员权限 /members<br/>操作审计 /audit] -.-> S3
  S14[订单/订阅 /orders /billing] -.-> S2
```

### 逐步核对

| 步 | 用户操作 | 真实行为 | 证据 |
|---|---|---|---|
| 1 | 注册/登录 | Cookie 会话 + refresh token，登录后可 `/auth/me` | `auth_service.py`、`/auth/*` |
| 2 | 进入工作台 | 显示我的项目数、进行中、已归档、最近项目；`OnboardingCard` | `pages/Dashboard.tsx` |
| 3 | 创建工程项目 | 表单填写名称/编号/五方单位/地址/类型/结构类型/面积/层数/工期/项目经理；可建组织项目 | `api/projects.py::create_project`、`pages/ProjectCreate.tsx` |
| 4 | 建立工程结构 | 手工增删节点，`node_type` 可填任意字符串（默认 `unit`） | `api/structures.py`、`pages/StructureManage.tsx` |
| 5 | 建立/选择资料目录 | 平台侧 `CatalogTemplate`（items 仅 code/name/parent_code/sort_order）→ 项目 `apply_catalog` 落成目录树，可 merge/preview | `catalog_service.py`、`pages/CatalogCenter.tsx` |
| 6 | 新建资料 | **必须**先选“已发布模板版本”，再选目录、结构节点、标题 | `document_service.create_document` |
| 7 | 编辑表格 | 单元格编辑、公式增量计算、规则校验（14 类规则） | `formula_service.py`、`rule_service.py`、`components/sheet-*` |
| 8 | 保存 | 乐观锁 `Document.version`，冲突返回 409；生成 `DocumentVersion` | `api/documents.py::save`、`test_v152_concurrency.py` |
| 9 | 质量检查 | 字段级/必填/数值/日期逻辑/重复资料/模板过期/基础信息冲突 | `quality_service.py` |
| 10 | 导出 | 单份 PDF/XLSX；批量 zip + manifest | `export_service.py`、`export_batch_service.py` |
| 11 | 订阅/下单 | 套餐、订单、支付（沙箱）、退款 | `commerce_service.py` |

## 4.3 断点清单（用户无法通过产品完成的事）

| # | 断点 | 用户实际遭遇 | 缺失能力 | 对应闭环 |
|---|---|---|---|---|
| ⛔1 | **没有资料计划** | 工作台“待办”只是“未完成资料”的倒序列表；用户不知道该做哪些资料、做几份、什么时候做 | `DocumentPlan` / `DocumentPlanItem` / 计划生成规则 | 闭环 A/B |
| ⛔2 | **没有施工工序** | 无法按“基础→主体→装饰”组织工作，也无法从工序推出应产生的资料 | `ConstructionProcess` / `ProcessDependency` / `ProcessDocumentRule` | 闭环 B |
| ⛔3 | **没有业务角色审核** | `/reviews` 是**模板**审核；资料只能改状态为 completed，无提交/退回/意见/整改 | `ApprovalTask` / `ApprovalRecord`、`Document.workflow_state` 启用 | 闭环 D |
| ⛔4 | **没有签认** | 无签认记录，无“谁在何时确认了什么版本” | `SignatureRecord` | 闭环 D |
| ⛔5 | **没有检验批/材料/试验实体** | 只有 3 个“示例（非法定标准）”模板可填，无法与部位、批次、报告建立关系 | `InspectionBatch` / `MaterialRecord` / `TestRecord` | 闭环 C |
| ⛔6 | **没有资料关联** | 复制资料才会写 `relation_type=copy`，无任何界面查看或建立关联 | `DocumentRelation` 扩展 + API + UI | 闭环 C |
| ⛔7 | **没有完整性判定** | 质量检查不会回答“这个分部还缺哪几份资料” | 以计划项为基准的缺项检查 | 闭环 C |
| ⛔8 | **没有组卷/移交** | 批量导出是“把勾选的资料打成 zip”，无卷、无卷内目录、无档号 | `ArchiveVolume` / `ArchiveItem` | 闭环 D |
| ⛔9 | **没有地区/专业标准库** | `Template.standard_code` 是自由文本，用户无法确认“这份表是不是陕西现行版本” | `Standard` / `StandardVersion` | 闭环 A |
| ⛔10 | **工程结构无语义** | `node_type` 是自由字符串，分部/分项/检验批只是名字不同，无划分规则、无层级约束 | 受控 `node_type` + 划分规则 | 闭环 A/C |

## 4.4 “从创建工程到竣工交付”可达性判定

| 阶段 | 能否完成 | 说明 |
|---|---|---|
| 创建工程 | ✅ | 完整 |
| 组织工程结构 | ⚠️ 部分 | 能建树，但没有专业划分语义 |
| 确定该做哪些资料 | ❌ | 无标准、无计划、无工序 |
| 编制单份资料 | ✅ | 表格/公式/校验/版本成熟 |
| 批量编制 | ⚠️ 部分 | 需人工指定模板与数量 |
| 资料间关联 | ❌ | 无 |
| 质量验收 | ❌ | 只有字段级检查 |
| 审核/整改/签认 | ❌ | 无 |
| 台账/完成率 | ⚠️ 部分 | 只有按状态的粗统计 |
| 组卷/竣工交付 | ❌ | 只有 zip 打包 |

**结论：当前用户可以从“创建工程”走到“逐份编制资料并导出 PDF”，但无法完成“该做哪些资料的确定”“验收与审核”“组卷与竣工交付”。这正好是 v2.0 要补的业务链。**
