# 37 · 归档目录 ↔ 组卷：显式关联与缺项对照

> 归档目录回答"应该有什么"，组卷回答"实际有什么"。两者之间此前没有桥。这一版加了一座**显式的**桥，并给出可核对的缺项清单。

## 37.1 为什么不用名称匹配

最省事的做法是拿目录条目的 `name` 去模糊匹配资料标题。这样做会在两个方向上同时出错：

- **漏报**：目录写"隐蔽工程验收记录（表 C.5.1）"，资料标题写"钢筋隐蔽验收记录"，匹配不上 → 系统说缺项，实际有；
- **误报**：目录写"施工记录"，资料标题写"施工记录汇总表"，模糊匹配命中 → 系统说齐了，实际是另一份东西。

缺项清单的价值全在可信。报错了，用户就要人工复核一遍，那还不如不做。所以关联放在数据里，由录入的人明确指定，系统只负责统计。

## 37.2 数据模型

`archive_items` 新增一列：

| 列 | 类型 | 约束 |
|---|---|---|
| `catalog_item_id` | `String(36)` | nullable，FK `archive_catalog_items.id`，`ON DELETE SET NULL` |

- **nullable**：历史卷内条目和"不想挂目录"的资料都不受影响；
- **SET NULL**：目录条目被删除时，卷内条目保留，只是退回"未挂目录"；
- **索引** `ix_archive_item_catalog`：缺项统计要按它 JOIN。

迁移 `f8a9b0c1d2e3`，用 `op.batch_alter_table`（SQLite 兼容），已在临时库实测 `MIG=0`。

## 37.3 接口

```
GET /api/v1/projects/{project_id}/archive-catalog-coverage
    ?catalog_code=JGJT185-2009&catalog_version=2009
```

```json
{
  "catalog_code": "JGJT185-2009",
  "catalog_version": "2009",
  "total": 2,
  "covered": 1,
  "missing": 1,
  "items": [
    {"catalog_item_id": "...", "item_no": 1, "category_code": "C5",
     "name": "隐蔽工程验收记录（表C.5.1）",
     "volume_id": "...", "archive_code": "A-001"},
    {"catalog_item_id": "...", "item_no": 2, "category_code": "C5",
     "name": "施工检查记录（表C.5.2）",
     "volume_id": null, "archive_code": null}
  ]
}
```

组卷时通过 `POST /archive-volumes/{volume_id}/items` 的 `catalog_item_id` 字段挂接；`PATCH /archive-items/{item_id}` 可改挂或解挂。无效 ID 直接 404 `CATALOG_ITEM_NOT_FOUND`，不会静默落一个悬空引用。

## 37.4 三个口径决定

**只统计 `archive_state == "archive"`（●）的目录条目。**

目录里 `○` 表示"过程保存，是否归档自行确定"。把它算进"应归档"会产生大量假缺项，用户第一次看就会发现不准，然后整个功能被忽略。`total` 因此是"必须归档的条目数"，不是"目录总条目数"。

**同一目录条目进多卷，只算覆盖一次。**

一份资料拆到两卷（比如正文和附件），在"有没有归档"这个问题上答案是"有"。统计用 `setdefault` 保留首个匹配，`covered` 不会超过 `total`。

**缺项按 `item_no` 升序返回。**

缺项清单的使用场景是"照着补"，顺序要和纸质目录一致，不然对不上。

## 37.5 测试

`backend/tests/test_v2_ledger_archive.py` 末尾新增 3 个用例：

1. `test_catalog_coverage_counts_archived_items_only` —— 目录 3 条（2 条 ●、1 条 ○），挂 1 条 → `total=2`、`covered=1`、`missing=1`，条目级 `volume_id`/`archive_code` 正确；
2. `test_catalog_coverage_counts_once_across_volumes` —— 同一目录条目进两卷，`covered` 仍为 1（两卷档号必须不同，因为档号在项目内唯一）；
3. `test_catalog_link_rejects_unknown_item` —— 无效 `catalog_item_id` → 404 `CATALOG_ITEM_NOT_FOUND`。

```
pytest tests/test_v2_ledger_archive.py -k catalog   → 3 passed
pytest tests/test_v2_ledger_archive.py tests/test_v2_archive_catalog.py → 17 passed
pytest -q（全量）                                    → 273 passed / 12 skipped
```

## 37.6 边界（必须知道）

1. **前端未接入**：`/archive-catalog` 页面目前只有目录浏览，没有项目维度的覆盖视图，缺项对照只能走 API；
2. **目录条目删除会解挂**：`SET NULL` 后卷内条目仍在，但缺项统计会把它重新算成"未归档"；
3. **不做反向校验**：卷内条目挂了目录条目，不代表名称一致，系统不检查语义；
4. **资料计划未接入**：`document_plans` 仍用陕西目录包草稿，与这张归档目录没有打通；
5. **只覆盖 `archive` 语义**：`process`/`none`/`unknown` 三种状态不参与统计。

## 37.7 下一步

前端缺项视图（选项目 + 选目录 → 缺项表 + 已归档条目跳转）是最自然的下一步。之后才谈把资料计划接到同一套目录上——那是"计划"与"归档"两个口径的合并，需要先确认业务上是否应该用同一份目录。
