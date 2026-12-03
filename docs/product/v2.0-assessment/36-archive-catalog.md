# 36 · 归档目录参考表（archive_catalog_items）

> 附录 A 的 332 行数据（35 号文档）之前无处安放：`standard_clauses` 是「条文号 + 一段文本」，装不下 7 列结构。这一篇记录新增的承载表、导入语义与实测结果。

## 36.1 为什么是"参考表"而不是项目表

产品里已经有两张归档相关的表：

| 表 | 性质 | 归属 |
|---|---|---|
| `archive_volumes` / `archive_items` | 项目**实际**组卷结果，锁定资料版本 | 单个项目 |
| `archive_catalog_items`（新） | 标准给出的**建议目录**，如 JGJ/T 185-2009 附录 A | 全局共享 |

两者不能合并。建议目录是"应该有哪些资料"，实际组卷是"这个项目收了哪些资料"。前者是模板，后者是事实。把它们塞进一张表，项目一多就会互相污染。

所以新表**没有 `project_id`**，与 `standards`、`standard_clauses` 同属全局参考数据。

## 36.2 表结构

```sql
CREATE TABLE archive_catalog_items (
    id                  VARCHAR(36) PRIMARY KEY,
    catalog_code        VARCHAR(64)  NOT NULL,   -- JGJ/T 185-2009
    catalog_version     VARCHAR(60)  NOT NULL,   -- 2009
    item_no             INTEGER      NOT NULL,   -- 目录内序号
    page_no             INTEGER,                 -- 来源页码（可空）
    category_code       VARCHAR(16)  NOT NULL,   -- A1..E4
    category_name       VARCHAR(100) NOT NULL,
    group_title         VARCHAR(100) NOT NULL,   -- 专业分组，如「电梯工程」
    name                VARCHAR(500) NOT NULL,   -- 工程资料名称
    source              VARCHAR(255) NOT NULL,   -- 工程资料来源
    construction_state  VARCHAR(16)  NOT NULL,   -- 施工单位去向
    supervision_state   VARCHAR(16)  NOT NULL,   -- 监理单位去向
    owner_state         VARCHAR(16)  NOT NULL,   -- 建设单位去向
    archive_state       VARCHAR(16)  NOT NULL,   -- 城建档案馆去向
    note                VARCHAR(500) NOT NULL,
    checksum            VARCHAR(64)  NOT NULL,
    created_at          TIMESTAMP    NOT NULL,
    updated_at          TIMESTAMP    NOT NULL,
    UNIQUE (catalog_code, catalog_version, item_no)
);
CREATE INDEX ix_archive_catalog_code_category
    ON archive_catalog_items (catalog_code, catalog_version, category_code);
CREATE INDEX ix_archive_catalog_name ON archive_catalog_items (name);
```

迁移：`alembic/versions/e7f8a9b0c1d2_v2_0_7_archive_catalog.py`，`down_revision = d6e7f8a9b0c1`。**只新增表，不改任何旧表。**

## 36.3 为什么要状态枚举，不直接存 ●○

原表的 `●`/`○` 是人读的符号，程序判断"这条要不要进归档"时必须再解释一次字形。所以落库时归一成四种状态：

| 原符号 | 状态 | 含义 |
|---|---|---|
| `●` | `archive` | 归档保存 |
| `○` | `process` | 过程保存，是否归档自行确定 |
| 空白 | `none` | 无标记 |
| `?` | `unknown` | 扫描件跨页裁切，无法确认 |

`unknown` 必须保留，不能当成 `none`——它代表"我们不知道"，不是"没有要求"。首轮转录有 3 个 `?`（p23 技术交底的监理列、p28 桩基检测报告的城建列、p29 木结构胶缝试验报告的城建列），后续按 600 dpi 单格复核全部定案（监理列空、城建列 `●`、城建列空），当前数据里 `unknown` 为 0。复核过程见文档 35 第 6 节。

## 36.4 逐行导入语义

与条文导入保持同一套判定，单行失败不中断整批：

| 动作 | 条件 | 写库 |
|---|---|---|
| `created` | 同 `(catalog_code, catalog_version, item_no)` 不存在 | 是 |
| `skipped` | 已存在且 `checksum` 相同 | 否 |
| `updated` | 已存在、内容变化、`overwrite=True` | 是 |
| `conflict` | 已存在、内容变化、`overwrite=False` | 否 |
| `rejected` | 缺 `catalog_code/version/name`、`item_no<=0`、状态非法、批内重复 | 否 |

拒绝码：

- `CATALOG_INCOMPLETE`：缺 `catalog_code` / `catalog_version` / `name`
- `CATALOG_INVALID_ITEM_NO`：`item_no` 不是正整数
- `CATALOG_INVALID_STATE`：状态列不是 `● ○ 空白 ?` 或四个枚举值
- `DUPLICATE_IN_PAYLOAD`：同一批次内 `(code, version, item_no)` 重复
- `CATALOG_CONFLICT`：同编号内容变化且 `overwrite=False`（`conflict` 动作）

`checksum = sha256(catalog_code|version|item_no|name|source|category_code|category_name|group_title|四个状态)`。

## 36.5 分组标题的解析规则

原表用「给排水及采暖工程」「电梯工程」这类分组行把 C6 再切细。CSV 里它们被记在 `备注` 列：

```
SECTION 给排水及采暖工程 在第4行前
```

导入脚本把 `SECTION xxx 在第N行前` 解析为 `group_title`，作用于**该行及其后续行**。

但分组不能无限延续，否则「电梯工程」会一路盖到 C7、C8、D、E 上（第一次实测就出现了 78 行全被标成电梯工程）。最终规则：

- 换 `category_code` 时，分组**默认清空**；
- 例外：分组名以类别字母开头时允许跨同类延续，所以「E 类其他资料」能从 E2 延续到 E3、E4。

规则写在 `scripts/import_archive_catalog.py` 的 `read_csv` 里，注释说明了原因。

## 36.6 API

| 方法 | 路径 | 权限 |
|---|---|---|
| `GET` | `/api/v1/archive-catalog` | 已登录，返回目录清单与统计（总数/归档数/待确认数） |
| `GET` | `/api/v1/archive-catalog/items` | 已登录，按 `catalog_code` / `catalog_version` / `category_code` / `q` 筛选，`limit`/`offset` |
| `POST` | `/api/v1/archive-catalog/import` | **仅 `system_admin`**，支持 `dry_run` / `overwrite` |

导入批上限 2000 条（`CatalogImportIn.items` 的 `max_length`），与条文导入的 500 条不同，因为目录条目本身更短、批量更大。

## 36.7 脚本

```bash
cd backend
python ../scripts/import_archive_catalog.py ../data/clauses/JGJT185-appendixA.csv \
    --admin <系统管理员用户名> \
    --catalog-code "JGJ/T 185-2009" --catalog-version 2009 \
    --dry-run --report /tmp/catalog-report.json
```

| 参数 | 作用 |
|---|---|
| `--admin` | 执行导入的系统管理员用户名（脚本会校验 `role == system_admin`） |
| `--catalog-code` / `--catalog-version` | 目录所属标准；CSV 里不含这两列，由参数注入 |
| `--dry-run` | 只计算，不写库、不写审计 |
| `--overwrite` | 同编号内容变化时覆盖；默认不覆盖，记 `conflict` |
| `--report` | 落盘 JSON 报告，含 `csv_line` 回填 |

退出码：`0` 无拒绝行；`2` 文件/用户/权限错误；`3` 存在 `rejected` 行。

## 36.8 实测

临时 SQLite `/tmp/catalog.db`，`alembic upgrade head` 后种一个 `system_admin`：

```
dry-run  : created=332 updated=0 skipped=0 conflict=0 rejected=0 dry_run=True  EXIT=0
正式导入 : created=332 updated=0 skipped=0 conflict=0 rejected=0 dry_run=False EXIT=0
重跑     : created=0   updated=0 skipped=332 conflict=0 rejected=0              EXIT=0
```

数据库核对：

```
TOTAL 332，DISTINCT_CHECKSUM 332（无重复）
类别分布：A1=7 A2=6 A3=9 A4=8 A5=8 B1=11 B2=3 B3=4 B4=5 B5=4 B6=8
          C1=11 C2=7 C3=9 C4=32 C5=35 C6=89 C7=40 C8=9 D=11 E1=8 E2=2 E3=4 E4=2

construction_state: archive=220 process=72  none=40  unknown=0
supervision_state : archive=76  process=200 none=55  unknown=1
owner_state       : archive=276 process=8   none=48  unknown=0
archive_state     : archive=159 process=0   none=171 unknown=2
```

四个状态列的计数与 CSV 逐格统计完全一致，没有丢失 ○。

分组解析后：「给排水及采暖工程」13、「建筑电气工程」9、「智能建筑工程」5、「通风与空调工程」10、「电梯工程」10、「E 类其他资料」8。

## 36.9 兼容性

- **只新增表、索引、端点**，不改任何旧表结构，不动 `archive_volumes` / `archive_items`；
- 新端点挂在 `/api/v1` 下，不改变既有路由；
- 表无 `project_id`，不涉及租户隔离；读取只要求登录，导入要求 `system_admin`；
- 迁移可回滚（`downgrade` 删索引与表），但**不要在有数据时回滚**——那会丢掉 332 行目录。

## 36.10 还没做的

1. **前端没有页面**。目前只能通过 API 和脚本使用，界面仍是空白。
2. **组卷时不能从目录挑选**。`archive_items` 仍是手工加资料的模型，两者的衔接（从建议目录一键生成项目资料计划）没做。
3. **没有和资料计划打通**。`document_plans` 的条目来源仍是目录包，不是这张表。
4. **数据未入库仓库**。CSV 在 `data/clauses/`（gitignore），仓库 PUBLIC，标准原文有版权。
5. **3 个 `unknown` 未消解**，需要回到原始 PDF 的跨页处人工确认。

## 36.11 下一步

按价值排序：

1. 组卷页面加「从归档目录挑选」：按 `archive_state` 分流，`archive` 默认勾选、`process` 由用户决定、`unknown` 标红要求确认；
2. 把这张表接进资料计划生成，替代目录包作为条目来源之一；
3. 消解 3 个 `unknown`。
