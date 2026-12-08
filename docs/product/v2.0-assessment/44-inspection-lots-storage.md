# 44 · 检验批参考数据的入库与查询

## 44.1 目标

GB50204 与 GB50203 的 21 份检验批 CSV 此前只存在于本地 `data/clauses/`（gitignored），产品里查不到。这一步把它们变成一张**全局参考表**，并提供只读查询页。

边界先说清：

- 本表是标准正文的结构化结果，**不是现场验收记录**；
- 不绑定项目、不生成资料、不判断某个工程是否合格；
- 标准原文有版权，CSV 仍不入库，只有结构化字段进数据库。

## 44.2 表结构

表 `inspection_lot_items`，迁移 `a9b0c1d2e3f4`（down `f8a9b0c1d2e3`）。

一行 = 一个检验批里的一个检查项目，或允许偏差表的一个子行。关键列：

| 列 | 说明 |
|---|---|
| `standard_code` / `standard_version` | 标准编号与版本，编号入库时去掉空格 |
| `division` / `subdivision` / `item_work` | 分部 / 子分部 / 分项 |
| `lot_id` / `lot_name` | 检验批标识与名称 |
| `category` | `主控项目` / `一般项目` / `未分类` |
| `seq` / `row_no` | 条款序号、原始行序；`row_no` 保证表格子行顺序 |
| `clause_no` / `item_name` | 条款号与检查项目 |
| `quality_standard` / `inspection_quantity` / `inspection_method` | 质量规定、检查数量、检验方法 |
| `sub_item` / `allowed_deviation` | 表格子行与允许偏差 |
| `source_page` / `verification` | 页码与校对方式 |
| `row_key` / `checksum` | 自然键哈希 / 内容哈希 |

约束：

- `UNIQUE(standard_code, row_key)`；
- 索引 `standard_code+standard_version`、`lot_name`、`clause_no`。

## 44.3 导入规则

`POST /api/v1/inspection-lots/import`（仅系统管理员），或命令行：

```bash
cd backend
.venv/bin/python ../scripts/import_inspection_lots.py \
  '../data/clauses/GB5020*-inspection-lots*.csv' \
  --admin <系统管理员用户名> --dry-run
```

- 逐行判定 `created/updated/skipped/conflict/rejected`，单行失败不中断整批；
- `row_key` 由 `lot_id + clause_no + seq + sub_item + allowed_deviation + item_name` 生成，重复导入幂等；
- `replace_lots=True` 时，同一个 `lot_id` 只保留本次 payload 里的行，标准修订后不留下旧行；
- 某个 lot 只要有一行 `rejected`，就不替换该 lot，避免坏 CSV 把旧数据清空；
- `standard_code` 去掉空格后入库，`GB 50204-2015` 与 `GB50204-2015` 会合并为同一标准。

实测一次性导入 21 份 CSV：

```
created=363 updated=0 skipped=0 conflict=0 rejected=0 deleted=0
GB50203-2011  93 行 / 6 个检验批
GB50204-2015 270 行 / 15 个检验批
```

再次 `--dry-run`：`skipped=363`，无 `rejected`。

## 44.4 查询接口

```
GET /api/v1/inspection-lots/standards
GET /api/v1/inspection-lots/lots?standard_code=GB50204-2015&standard_version=2015
GET /api/v1/inspection-lots?standard_code=&standard_version=&lot_name=&category=&q=&limit=&offset=
```

列表返回 `{total, items}`，支持按标准、检验批、类别、关键词（检查项目/质量规定/条款号/子项）筛选；按 `row_no` 保持 CSV 原始顺序。

## 44.5 前端

新增 `/inspection-lots` 页面「检验批库」：

- 顶部显示已入库标准数、检验批数、检查项目数；
- 标准下拉 → 检验批下拉 → 类别 → 关键词；
- 表格列：类别、条款、检查项目、质量验收规定、允许偏差、检查数量、检验方法、页码；
- 服务端分页，每页 50 条；
- 只读，不提供编辑和导入入口。

导航在 `AppLayout` 的「归档目录参考」之后，路由在 `App.tsx`。

## 44.6 测试

- `backend/tests/test_v2_inspection_lots.py`：3 用例
  1. 导入幂等 + 同 lot 删除旧行；
  2. 标准/检验批/关键词筛选与汇总；
  3. 非法类别 `rejected`、非管理员 403。
- `frontend/tests/inspection-lots.test.tsx`：1 用例，验证标准加载、表格内容与查询参数。
- 迁移在临时 SQLite 实测 `alembic upgrade head` 成功，表与列齐全。

## 44.7 未完成

1. GB50202-2018 已完成 77 份 CSV / 944 行结构化并实测入库，见 doc 46；其余 5 部（GB50207、GB50208、GB50209、GB50303、GB50411）尚未结构化；
2. 本表尚未与资料计划、资料模板或现场验收记录建立外键；
3. 前端未提供导入界面，导入仍走 CLI/管理员 API；
4. `verification` 目前只接受 `visual_verified_300dpi`，未校对数据不能入库。
