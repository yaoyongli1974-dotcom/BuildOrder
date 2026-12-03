# 14 · 地区标准与模板治理

> 核心立场：**标准是产品的“法律依据层”，宁可标“待核实”，也不能伪造。**
> 本轮只做治理设计与核实状态登记，**不导入任何未经核实的模板**。

## 14.1 为什么标准必须先于模板

当前 `Template.standard_code/standard_name/standard_version` 是**自由文本**，任何模板都可以自称“符合 GB 50300”。这带来三个问题：

1. 无法回答“陕西省房建工程，现行有效的地方标准是哪一版”；
2. 标准换版时无法计算“哪些模板受影响”；
3. 用户无法判断模板是否仍适用，AI 也无法可靠引用条文。

因此 v2.0 引入 `standards` / `standard_versions` / `standard_applicability` / `standard_sets` 四层，模板通过 `templates.standard_id` 挂靠。

## 14.2 标准核实状态（必须如实呈现）

| 标准编号 | 名称 | 核实状态 | 依据 |
|---|---|---|---|
| **DB 61/T 5121-2025** | 《建筑工程资料管理规程》 | **部分核实** | 公开检索多次命中该编号+名称（道客巴巴/人人文库/标准网/筑业网）；**发布主体、发布日期、实施日期、适用范围未取得官方原文** |
| **DB61/T 5057-2023** | — | **未能确认（疑编号有误）** | 公开检索无任何相关命中，返回结果与该编号无关 |
| GB 50300-2013 | 《建筑工程施工质量验收统一标准》 | 行业通行（未在库内核实原文） | 筑业范例书明确标注；作为**分部分项划分参考**，非陕西地方资料规程 |
| GB/T 50328-2014 | 《建设工程文件归档规范》 | 行业通行（未在库内核实原文） | 归档移交的通用依据，具体以当地城建档案馆要求为准 |

系统内字段 `standard_versions.verification_state`：

| 取值 | UI 呈现 | 允许用途 |
|---|---|---|
| `verified` | 绿色“已核实” + 来源链接 | 可用于计划生成、组卷依据 |
| `partial` | 黄色“部分核实” + 说明 | 可用于内部试用，导出件标注“依据待复核” |
| `unverified` | 灰色“待核实” | **不得**作为交付依据，仅供研究 |

> 当前不得把 DB 61/T 5121-2025 标为 `verified`；DB61/T 5057-2023 不得入库（先核实编号）。

## 14.3 标准治理流程图

```mermaid
flowchart LR
  A[标准征集<br/>公开渠道/官方公告] --> B{取得官方原文?}
  B -->|否| C[登记为 unverified<br/>仅记录编号名称来源]
  B -->|是| D[录入 metadata<br/>发布主体/日期/实施/范围]
  D --> E[法务/业务复核]
  E --> F[verified + source_url]
  F --> G[绑定目录模板]
  G --> H[组装 standard_set]
  H --> I[灰度: 单个试点项目]
  I --> J{计划生成可用?}
  J -->|否| K[回到 G 修正]
  J -->|是| L[active 发布]
  C --> M[不得生成计划/不得导出为合规依据]
```

## 14.4 标准包（StandardSet）设计

一个标准包 = 某地区 × 某专业 × 某工程类型下，**一组标准版本 + 一套目录模板 + 一套划分规则**。

示例（目标，非现状）：

| 字段 | 值 |
|---|---|
| code | `SS-SN-FJ-2025` |
| name | 陕西省房屋建筑工程资料标准包（2025） |
| region_code | `610000` |
| professional_category | `土建` |
| engineering_type | `房屋建筑` |
| members | DB 61/T 5121-2025（primary，`partial`）、GB 50300-2013（reference）、GB/T 50328-2014（reference，归档） |

**范围控制**：第一阶段只做“陕西省 × 房屋建筑 × 土建专业”一个包，安装/装饰/市政延后。

## 14.5 模板治理生命周期

```mermaid
stateDiagram-v2
  [*] --> draft: 导入/新建
  draft --> reviewing: 提交审核(复用 TemplateReview)
  reviewing --> approved: 会签通过
  reviewing --> draft: 退回
  approved --> active: 发布版本
  active --> deprecated: 标准换版/停用
  deprecated --> archived: 保留历史
  active --> active: 发布新版本(version+1)
```

与现有代码的对应：`Template.status`（draft/active/archived）+ `review_state` + `TemplateVersion.status/published_at` 已实现，**无需重建**。v2 新增：

| 新增项 | 说明 |
|---|---|
| `templates.standard_id` | 挂靠标准 |
| `templates.region_code`（可选） | 从标准推导，冗余便于筛选 |
| `template_versions.standard_version_id` | 版本级绑定（同模板可跨标准版本） |
| `template_versions.clause_refs` | 条文编号数组（用于填表提示与校验） |

## 14.6 目录模板（CatalogTemplate）升级

现状 `items` 只有 `{code,name,parent_code,sort_order}`。v2 扩展每项：

```json
{
  "code": "04.02.01",
  "name": "钢筋原材检验批质量验收记录",
  "parent_code": "04.02",
  "sort_order": 1,
  "node_kind": "inspection",
  "required_qty": 1,
  "template_code": "TPL-MAT-REBAR",
  "clause_refs": ["DB 61/T 5121-2025 5.3.2"],
  "professional": "土建"
}
```

**兼容**：旧 items 缺字段时按 `node_kind='category'`、`required_qty=null` 处理，不参与计划生成（因此旧目录不会突然产生大量计划项）。

## 14.7 标准变更影响分析

当某标准版本 `superseded`：

| 影响面 | 检测方式 | 输出 |
|---|---|---|
| 模板 | `templates.standard_id` + `standard_version_id` 匹配 | 受影响模板清单 |
| 目录 | `catalog_templates.standard_id` + items.clause_refs | 受影响目录节点 |
| 项目 | `projects.standard_set_id` 含该版本 | 受影响项目 |
| 资料 | `documents` 关联的模板版本 | 受影响资料（需迁移评估，不自动改） |
| 计划 | `plan_items.template_id` | 新计划项应使用新版本 |

提供只读接口 `GET /api/v1/admin/standards/{id}/impact`，返回上述统计。**不自动迁移用户资料**，只给建议与人工确认入口（复用 `DocumentMigration`）。

## 14.8 模板导入规则（防伪造）

| 规则 | 说明 |
|---|---|
| 必须有 `standard_id` 或显式 `standard_source=original` | 原创模板必须标注“非任何法定表格” |
| `verification_state=verified` 的标准才允许“合规”标识 | 否则导出件加水印“依据待核实” |
| 导入必须记录 `source_url`/`source_note` | 审计可追溯 |
| 禁止批量抓取商业模板库 | 版权与合规红线 |
| 模板字段必须过 `template.schema.json` 校验 | 复用现有 schema |
| 标题/编号不得冒充法定表号 | 例如不得写“陕建资表 01”除非有依据 |

## 14.9 陕西样板的最小内容清单（P1 交付）

| 内容 | 数量（目标） | 说明 |
|---|---|---|
| 标准记录 | 2 | DB 61/T 5121-2025（partial）、GB 50300-2013（reference） |
| 标准包 | 1 | `SS-SN-FJ-2025` |
| 目录模板 | 1 套 | 覆盖 地基与基础/主体结构/建筑装饰装修/屋面/给排水与采暖/电气 六个分部骨架 |
| 目录节点 | 60–120 | 先做“结构骨架 + 关键检验批”，不求全 |
| 模板 | 20–30 | 优先：检验批、隐蔽验收、材料报验、复试委托、施工记录 |
| 划分规则 | 1 套 | 分部→子分部→分项 的静态映射 |

> 数量是目标而非承诺；**宁可少而准，不可多而假**。

## 14.10 治理责任与审计

| 动作 | 角色 | 审计字段 |
|---|---|---|
| 标准创建/更新 | system_admin | operator、before/after、source_url |
| 标准核实状态变更 | system_admin + 复核人 | 必须附来源链接与说明 |
| 标准包发布 | system_admin | 成员列表快照 |
| 模板绑定标准 | 企业管理员/system_admin | 变更记录 |
| 项目切换标准包 | project owner | `reason` 必填 |

所有动作写入 `audit_logs`（复用现有），并在标准详情页展示“变更历史”。
