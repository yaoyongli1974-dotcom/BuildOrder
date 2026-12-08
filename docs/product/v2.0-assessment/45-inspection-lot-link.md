# 45 · 检验批库 ↔ 项目质量台账：挂接与覆盖对照

## 45.1 为什么挂接而不是复制

检验批库是全局标准参考数据；项目里的检验批是实际发生的质量记录。两者不是同一件事，不能把 363 行标准文本复制到每个项目。

做法是在 `inspection_batches` 加一个可空外键 `inspection_lot_item_id`，指向 `inspection_lot_items.id`。项目批次可以挂到某一检验批目录条目上，也可以完全不挂——历史批次不受影响。目录条目删除时外键 `SET NULL`，批次本身保留。

## 45.2 数据模型与迁移

| 列 | 类型 | 约束 |
|---|---|---|
| `inspection_lot_item_id` | `String(36)` | nullable，FK `inspection_lot_items.id`，`ON DELETE SET NULL` |
| 索引 | `ix_batch_inspection_lot` | 覆盖统计按它 JOIN |

迁移 `b0c1d2e3f4a5`，`batch_alter_table("inspection_batches")` 加列 + FK + 索引，已在临时 SQLite 实测通过。

## 45.3 接口

```
GET /api/v1/projects/{project_id}/inspection-lot-coverage
    ?standard_code=GB50203-2011&standard_version=2011
```

返回 `{standard_code, standard_version, total, covered, missing, items[]}`。每个 item 含 `lot_id / lot_name / division / subdivision / item_work / total / batch_id / batch_no / conclusion`；未挂接时 `batch_id/batch_no/conclusion` 为 null。

项目批次的新建、编辑接口 `POST /projects/{id}/inspection-batches`、`PATCH .../{batch_id}` 均接受 `inspection_lot_item_id`。无效 ID → 404 `INSPECTION_LOT_ITEM_NOT_FOUND`，不会静默写悬空引用。

## 45.4 统计口径

**按 lot 统计，不按行统计。**

检验批库的一批里有若干检查项目行（例如表 5.3.3 有 12 子行），它们属于同一个检验批。覆盖统计按 `lot_id` 聚合：

- `total`：该标准下检验批数量（不是检查项目行数）；
- `covered`：至少有一个项目批次挂到该 lot 的数量；
- `missing`：没有任何项目批次挂接的 lot 数量。

同一检验批在项目里拆成多个批次（例如不同施工部位各做一批），`setdefault` 保留首个匹配，`covered` 不会虚增。这与归档目录缺项对照的口径一致。

## 45.5 前端

- **质量记录页 / 检验批 Tab**：新建、编辑批次时可选「检验批库」——先选标准，再选检验批条目；表格新增「检验批库」列，已挂接显示 Tag。
- **检验批库页**：新增「项目检验批对照」区，选项目后显示应建检验批、已建、缺项、完成度，以及逐批对照表。

## 45.6 测试

`backend/tests/test_v2_inspection_lot_link.py` 3 用例：

1. 导入 3 行（砖砌体 2 + 砂浆 1），建批次挂 `5.2.1` → `total=2 / covered=1 / missing=1`，砖砌体批次号 `IB-001`，砂浆未建批次；
2. 同一检验批建两个批次 → `covered` 仍为 1；
3. 无效 `inspection_lot_item_id` → 404 `INSPECTION_LOT_ITEM_NOT_FOUND`；非管理员导入 → 403 `ADMIN_REQUIRED`。

前端 `frontend/tests/inspection-lots.test.tsx` 增加项目选择后展示覆盖情况的用例。

## 45.7 边界

1. 本轮没有改资料计划的生成逻辑，`document_plan_items.source` 仍为 `catalog/process/manual`；
2. 没有把检验批行写进资料台账 `ledger` 的 rows/matrix；
3. 覆盖统计只认显式挂接，不做名称模糊匹配；
4. 目录条目没有 `?` 或置信度概念——CSV 都是 300dpi 看图校对过的，存疑处在 note 里。
