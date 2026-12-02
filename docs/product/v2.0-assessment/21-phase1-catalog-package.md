# 21 · Phase 1 补全：陕西房建目录包与目录—标准约束

> 分支 `phase1/standards-foundation`，基于 master `4aaa84b`。本文件记录 Phase 1 由“空骨架”补到“可验证业务量级”的增量。

## 21.1 为什么需要这一步

`20-phase1-implementation-log.md` 的已知未完成第 1 项是“陕西目录包内容为空”。若不补：

- 闭环 A 的验收标准“一次生成 ≥150 项资料计划”没有输入依据；
- 标准包 `SS-SN-FJ-2025` 只有 3 个标准成员、0 个目录节点，工程挂包后不产生任何目录；
- Phase 2 的“工序 → 规则 → 计划项”缺少可对照的目录基线。

## 21.2 交付内容

### 1. 目录包种子上线

`scripts/seed_shaanxi_catalog.py`：

| 项 | 值 |
|---|---|
| 目录编码 | `CT-SN-FJ-2025` v1 |
| 名称 | 陕西省房屋建筑工程资料目录（骨架） |
| 地区 | `610000`（陕西） |
| 专业 | 房屋建筑 |
| 工程类型 | 房屋建筑工程 |
| 绑定标准 | `GB 50300-2013`（必须已存在，否则 exit 2） |
| 节点总数 | **114** |
| 结构 | 10 个分部 → 98 个子分部 → 6 个分项（仅 `SN-FJ-02-01` 混凝土结构下样板） |
| 语义字段 | 分部 `required_qty=null`（不参与计划）；子分部/分项 `required_qty=1`；`default_template_code=""`；`standard_clause_refs=[]` |
| 初始状态 | `draft`；`--publish` 才发布 |
| 幂等 | 同 code 已存在输出 `CATALOG_SEED_EXISTS` 并 exit 0 |

实测：

```
CATALOG_SEED_OK
  code=CT-SN-FJ-2025 v1 nodes=114 status=draft standard=GB 50300-2013 region=610000
  未核实：分项层仅样板、无表格、无条文；发布前必须人工核对。
```

**明确边界：这是结构骨架，不是合规资料库。** 分项层只做了 6 个样板，`required_qty` 全部为 1 是占位值，未绑定任何模板与条文，全部依赖标准自身仍为 `unverified`。

### 2. 目录发布强制关联标准

`catalog_service.publish_catalog` 新增：

```python
if row.region_code and not row.standard_id:
    err(422, "CATALOG_STANDARD_REQUIRED", "含地区语义的目录模板必须关联标准后才能发布")
```

兼容策略：`region_code` 为空的 v1.6.0 旧式目录不受限制，可继续发布——不破坏既有数据与流程。

`create_catalog` / `create_version` 会校验 `standard_id` 存在（否则 404 `STANDARD_NOT_FOUND`），`create_version` 继承基线目录的地区/专业/标准。

### 3. 目录模板携带地区/专业/标准

`CatalogTemplate` 三列（Phase 1 已加）正式进入 API：

- `CatalogIn` / `CatalogOut`：`region_code`、`professional_category`、`standard_id`；
- `GET /catalogs` 支持 `region_code`、`professional_category` 过滤；
- 前端 `CatalogCenter` 列表新增「地区」「标准」列，创建表单新增地区编码、专业分类、关联标准（含“未核实”标记）。

### 4. 语义字段穿透验证

新增 `backend/tests/test_v2_catalog_package.py`（6 用例）确认：

- 骨架形状：10 分部、60–120 节点、深度 {1,2,3}、叶子 `required_qty=1`、分项仅 6 个且前缀 `SN-FJ-02-01-`；
- 地区目录无标准 → 发布 422；无地区旧目录 → 可发布；
- 带标准 → 可发布；未知 `standard_id` → 404；
- `region_code` 过滤生效；
- `apply_catalog` 后 `document_categories` 正确写入 `catalog_node_code` / `required_qty` / `default_template_code` / `standard_clause_refs`；
- 手工旧目录 `required_qty=None`、`catalog_node_code=""`、`standard_clause_refs=[]`（不产生计划项）。

## 21.3 验证结果

| 检查 | 结果 |
|---|---|
| `pytest tests/test_v2_catalog_package.py` | 6 passed |
| `pytest tests/test_v2_catalog_package.py tests/test_v2_standards.py tests/test_v14_product.py` | 23 passed（修正 1 处断言：`created` 返回编码列表而非计数） |
| 全量后端 `pytest` | **207 passed, 12 skipped**（251s） |
| 迁移 | 无新迁移；`upgrade head` 已在 SQLite 验证至 `e1f2a3b4c5d6` |
| 种子脚本 | 首跑 `CATALOG_SEED_OK` 114 节点；重跑 `CATALOG_SEED_EXISTS` |
| 前端 `tsc --noEmit` | 无错误 |
| 前端 `eslint` | 新增/修改文件无告警 |
| 前端 `npm run test` | 97 passed / 18 files |

## 21.4 仍未完成（Phase 1 收尾清单）

1. **分项层未铺满**：只做了混凝土结构 6 个分项；全专业铺开需按分部逐一对照 GB 50300-2013 附录 B 划分表；
2. **目录未绑定模板**：`default_template_code` 全为空，需真实模板库存在后才能填；
3. **条文未关联**：`standard_clause_refs` 全为空，需标准原文入库；
4. **标准仍未核实**：`GB 50300-2013` 等 3 条标准 `verification_state=unverified`，未取得官方原文；
5. **标准变更影响分析未实现**（Phase 1 计划项，当前仅有人工提示）；
6. **模板—标准强制关联未启用**：`templates.standard_id` 仍可空，仅在“目录发布”处做了地区约束。

## 21.5 对 Phase 2 的输入

Phase 2 生成资料计划时可直接使用：

- `document_categories.required_qty`（每部位应做份数）+ `default_template_code`（模板）；
- `projects.standard_set_id`（标准包）与 `region_code`/`professional_category`；
- 工序规则 `process_document_rules` 将通过 `category_code` 命中上述目录节点，实现“工序触发资料”。

即：**目录节点是计划项的模板，工序规则是计划项的触发器，部位是计划项的展开维度。**
