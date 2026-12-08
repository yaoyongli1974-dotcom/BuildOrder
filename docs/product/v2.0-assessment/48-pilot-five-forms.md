# 48 · 纠偏第一批：5 张表、1 条链、1 个数据字典

> 这一批不是「陕西官方表格库」，而是**表间派生引擎的验证样机**。  
> 表名取自 GB 50204-2015 的检验批/施工记录口径；陕西地方表号、表头、签字栏必须拿到官方表格后再替换，不能拿国标表号冒充地方表。

## 48.1 选表原则

第一批只选同时满足四个条件的表：

1. 资料员高频使用；
2. 同一部位、同一时间形成，数据天然重复；
3. 表与表之间有明确的取数关系；
4. 已有可靠的标准依据，不需要编造数值。

最终选混凝土结构一个施工段的 5 张表：

| 编号 | 表名 | 类型 | 作用 |
|---|---|---|---|
| F-CON-01 | 模板安装检验批质量验收记录 | 检验批 | 模板支设完成、浇筑前验收 |
| F-CON-02 | 钢筋安装检验批质量验收记录 | 检验批 | 钢筋绑扎完成、浇筑前验收 |
| F-CON-03 | 钢筋隐蔽工程验收记录 | 隐蔽验收 | 钢筋被混凝土覆盖前的隐蔽证据 |
| F-CON-04 | 混凝土浇筑记录 | 施工记录 | 实际浇筑过程数据 |
| F-CON-05 | 混凝土施工检验批质量验收记录 | 检验批 | 浇筑完成后的施工质量验收 |

这条链的顺序是：

```
模板安装检验批 ─┐
                ├─→ 混凝土浇筑记录 ─→ 混凝土施工检验批
钢筋安装检验批 ─┴─→ 钢筋隐蔽验收记录
```

## 48.2 工程数据字典

所有表共用一份数据源，资料员只维护这里：

| 键 | 含义 | 类型 | 示例 |
|---|---|---|---|
| `project.name` | 工程名称 | text | 西安市示范住宅工程 |
| `project.code` | 工程编号 | text | DEMO-2026-001 |
| `project.address` | 工程地点 | text | 西安市雁塔区 |
| `project.build_unit` | 建设单位 | text | 示范建设单位 |
| `project.construction_unit` | 施工单位 | text | 示范施工单位 |
| `project.supervision_unit` | 监理单位 | text | 示范监理公司 |
| `project.design_unit` | 设计单位 | text | 示范设计院 |
| `project.manager` | 项目经理 | text | 张三 |
| `structure.unit` | 楼栋/单位工程 | text | 1号楼 |
| `structure.floor` | 楼层 | text | 3层 |
| `structure.part` | 施工部位 | text | 3层顶板 |
| `structure.axis` | 轴线范围 | text | 1–8/A–D |
| `doc.date` | 资料形成日期 | date | 2026-12-08 |
| `doc.author` | 资料员 | text | 李四 |
| `doc.supervisor` | 专业监理工程师 | text | 王五 |

规则：

- 字典里已有值的字段，表内只读显示，不允许逐表重填；
- 字典里没有的字段，表内可以补录，补录后回写字典；
- 修改字典时，未归档的表同步更新；已归档的表保留版本快照，不静默改历史。

## 48.3 五张表的字段字典

> 下面是**逻辑字段**，不是最终打印表头。正式表头以陕西官方表格为准。

### F-CON-01 模板安装检验批

| 字段键 | 含义 | 类型 | 来源 |
|---|---|---|---|
| `header.project` | 工程名称 | text | `project.name` |
| `header.unit` | 施工单位 | text | `project.construction_unit` |
| `header.supervision` | 监理单位 | text | `project.supervision_unit` |
| `header.part` | 施工部位 | text | `structure.part` |
| `header.axis` | 轴线范围 | text | `structure.axis` |
| `header.date` | 验收日期 | date | `doc.date` |
| `header.doc_no` | 资料编号 | text | 按规则生成/手填 |
| `template.type` | 模板类型 | select | 手填 |
| `template.support` | 支架体系 | text | 手填 |
| `template.dimensions` | 模板几何尺寸 | text | 手填/测量 |
| `template.flatness` | 表面平整度 | number | 手填/测量 |
| `template.verticality` | 垂直度 | number | 手填/测量 |
| `template.joints` | 接缝处理 | text | 手填 |
| `inspection.result` | 检验结果 | select | 手填 |
| `signature.operator` | 施工员 | text | `doc.author` |
| `signature.supervisor` | 监理工程师 | text | `doc.supervisor` |

### F-CON-02 钢筋安装检验批

| 字段键 | 含义 | 类型 | 来源 |
|---|---|---|---|
| `header.*` | 同 F-CON-01 | text/date | 数据字典 |
| `rebar.grade` | 钢筋牌号 | select | 手填 |
| `rebar.spec` | 规格 | text | 手填 |
| `rebar.quantity` | 数量 | number | 手填 |
| `rebar.spacing` | 间距 | number | 手填/测量 |
| `rebar.cover` | 保护层厚度 | number | 手填/测量 |
| `rebar.connection` | 连接方式 | select | 手填 |
| `rebar.joint_percent` | 接头百分率 | number | 手填 |
| `rebar.anchorage` | 锚固长度 | number | 手填/测量 |
| `inspection.result` | 检验结果 | select | 手填 |
| `signature.*` | 签字栏 | text | 数据字典 |

### F-CON-03 钢筋隐蔽工程验收记录

| 字段键 | 含义 | 类型 | 来源 |
|---|---|---|---|
| `header.*` | 同 F-CON-02 | text/date | 数据字典 |
| `hidden.rebar_grade` | 钢筋牌号 | select | F-CON-02 `rebar.grade` |
| `hidden.rebar_spec` | 规格 | text | F-CON-02 `rebar.spec` |
| `hidden.quantity` | 数量 | number | F-CON-02 `rebar.quantity` |
| `hidden.spacing` | 间距 | number | F-CON-02 `rebar.spacing` |
| `hidden.cover` | 保护层厚度 | number | F-CON-02 `rebar.cover` |
| `hidden.connection` | 连接方式 | select | F-CON-02 `rebar.connection` |
| `hidden.joint_percent` | 接头百分率 | number | F-CON-02 `rebar.joint_percent` |
| `hidden.inspection_no` | 对应检验批编号 | text | F-CON-02 `header.doc_no` |
| `hidden.date` | 隐蔽验收日期 | date | `doc.date` |
| `hidden.attachment` | 影像/附件 | file[] | 手填 |
| `signature.*` | 签字栏 | text | 数据字典 |

### F-CON-04 混凝土浇筑记录

| 字段键 | 含义 | 类型 | 来源 |
|---|---|---|---|
| `header.*` | 工程/单位/部位/轴线 | text | 数据字典 |
| `pour.date` | 浇筑日期 | date | 手填 |
| `pour.start` | 开始时间 | time | 手填 |
| `pour.end` | 结束时间 | time | 手填 |
| `pour.grade` | 混凝土强度等级 | select | 手填 |
| `pour.volume` | 浇筑方量（m³） | number | 手填 |
| `pour.slump` | 坍落度（mm） | number | 手填/试验 |
| `pour.method` | 浇筑方式 | select | 手填 |
| `pour.weather` | 天气 | text | 手填 |
| `pour.specimen_no` | 试块编号 | text[] | 手填/试验 |
| `pour.formwork_check` | 模板检验批编号 | text | F-CON-01 `header.doc_no` |
| `pour.rebar_check` | 钢筋检验批编号 | text | F-CON-02 `header.doc_no` |
| `signature.*` | 签字栏 | text | 数据字典 |

### F-CON-05 混凝土施工检验批

| 字段键 | 含义 | 类型 | 来源 |
|---|---|---|---|
| `header.*` | 工程/单位/部位/轴线 | text | 数据字典 |
| `lot.grade` | 混凝土强度等级 | select | F-CON-04 `pour.grade` |
| `lot.date` | 浇筑日期 | date | F-CON-04 `pour.date` |
| `lot.volume` | 浇筑方量 | number | F-CON-04 `pour.volume` |
| `lot.slump` | 坍落度 | number | F-CON-04 `pour.slump` |
| `lot.specimen_no` | 试块编号 | text[] | F-CON-04 `pour.specimen_no` |
| `lot.curing` | 养护方式 | select | 手填 |
| `lot.result` | 检验结果 | select | 手填 |
| `signature.*` | 签字栏 | text | 数据字典 |

## 48.4 派生关系矩阵

第一版只支持四种转换，够用且可解释：

- `copy`：原值复制；
- `map`：枚举映射（如 `C30 → 30`）；
- `sum`：求和；
- `format`：模板字符串（如 `"{project.code}-{structure.floor}-{seq}"`）。

| 序号 | 源表 | 源字段 | 目标表 | 目标字段 | 转换 |
|---|---|---|---|---|---|
| 1 | 数据字典 | `project.*` | 全部 5 张 | `header.*` | copy |
| 2 | 数据字典 | `structure.*` | 全部 5 张 | `header.part/axis` | copy |
| 3 | F-CON-01 | `header.doc_no` | F-CON-04 | `pour.formwork_check` | copy |
| 4 | F-CON-02 | `header.doc_no` | F-CON-04 | `pour.rebar_check` | copy |
| 5 | F-CON-02 | `rebar.grade` | F-CON-03 | `hidden.rebar_grade` | copy |
| 6 | F-CON-02 | `rebar.spec` | F-CON-03 | `hidden.rebar_spec` | copy |
| 7 | F-CON-02 | `rebar.quantity` | F-CON-03 | `hidden.quantity` | copy |
| 8 | F-CON-02 | `rebar.spacing` | F-CON-03 | `hidden.spacing` | copy |
| 9 | F-CON-02 | `rebar.cover` | F-CON-03 | `hidden.cover` | copy |
| 10 | F-CON-02 | `rebar.connection` | F-CON-03 | `hidden.connection` | copy |
| 11 | F-CON-02 | `rebar.joint_percent` | F-CON-03 | `hidden.joint_percent` | copy |
| 12 | F-CON-04 | `pour.grade` | F-CON-05 | `lot.grade` | copy |
| 13 | F-CON-04 | `pour.date` | F-CON-05 | `lot.date` | copy |
| 14 | F-CON-04 | `pour.volume` | F-CON-05 | `lot.volume` | copy |
| 15 | F-CON-04 | `pour.slump` | F-CON-05 | `lot.slump` | copy |
| 16 | F-CON-04 | `pour.specimen_no` | F-CON-05 | `lot.specimen_no` | copy |

第一版不做：

- 自动判定「合格/不合格」；
- 自动填写监理意见、签字、盖章；
- 自动推算检验批容量和抽样数量；
- 自动生成检测结论。

这些必须有明确规则和人工确认，不能由系统猜。

## 48.5 页面流程

```
进入「资料员模式」
  ↓
选择工程（或新建工程）
  ↓
选择「混凝土结构 · 3层顶板」
  ↓
系统列出应做 5 张表，显示：
  - 已填
  - 可自动生成（绿色）
  - 需手填（灰色）
  ↓
点「钢筋安装检验批」开始填
  ↓
保存后，右侧出现「可生成：钢筋隐蔽验收记录」
  ↓
点生成 → 自动带入 7 个字段 → 补 2 个字段 → 打印
```

关键交互：

- 已由字典填充的字段显示锁图标和来源；
- 派生字段显示「来自 F-CON-02」；
- 用户可覆盖派生值，但覆盖后标记「已修改」，源表变化不再自动覆盖；
- 生成新表时保留来源快照，保证可追溯。

## 48.6 打印版式

第一版只做 A4 纵向、单表打印：

- 表头：工程名称、编号、部位、日期；
- 主表：检验项目、质量要求、检查结果；
- 签字栏：施工员、质量员、监理工程师；
- 页脚：表号、页码、生成时间（不伪造签字）。

导出顺序：

1. 浏览器打印（CSS `@media print`）；
2. PDF；
3. Word/Excel 放到第二批。

## 48.7 尚未确认的事项

1. **陕西地方表号、表头、签字栏未取得官方表格**：本批只用国标口径验证数据流，不能作为陕西合规资料交付；
2. **检验批容量和抽样数量**：需按 GB 50300 和专业验收规范确定，首版不自动计算；
3. **混凝土强度评定**：涉及 GB/T 50107 的统计/非统计方法，首版只做试块数据汇总，不自动下结论；
4. **钢筋隐蔽验收的附件要求**：按当地监督机构要求，首版只提供附件上传，不规定必须几张照片；
5. **表内具体验收项目**：需逐表对照正式表格，不能从检验批库直接反推成法定表头。

## 48.8 两周验证计划

| 时间 | 任务 | 产出 |
|---|---|---|
| 第 1–2 天 | 定数据字典和 5 张表字段 | 本文件评审通过 |
| 第 3–4 天 | 用现有模板系统建 5 个原型模板 | 可打开、可保存 |
| 第 5–6 天 | 做「选表 → 填表」页面 | 资料员模式第一屏 |
| 第 7–8 天 | 做派生规则和生成动作 | F-02→F-03、F-04→F-05 跑通 |
| 第 9–10 天 | 做 A4 打印样式 | 5 张表可打印 |
| 第 11–12 天 | 找 3 个真实资料员试用 | 记录每张表耗时和重复填写字段 |
| 第 13–14 天 | 修正字段和交互 | 形成第二版字段字典 |

验收只看一个数字：

> 填完 F-CON-02 后，生成 F-CON-03 时，用户还需要手工输入几个字段？  
> 目标：≤ 2 个。做不到，派生规则就没有价值。
