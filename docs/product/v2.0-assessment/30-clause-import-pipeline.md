# 30 · 条文库导入管道

> 定位：条文库是 AI 引用与“有来源不输出”的前提，但它同时是**最容易造假**的地方。本管道只负责把**已有授权文本**安全、可追溯、可核对地送进系统；系统不生成、不改写、不推断任何条文。

## 30.1 为什么需要一条管道

现状：`standard_clauses` 表与 `POST /ai/clauses/import` 已存在（v1.5），但：

| 现状问题 | 后果 |
|---|---|
| 整批 422 | 一条脏数据让 500 条全部失败，无法批量作业 |
| 无预演 | 导入前不知道会新增/覆盖什么，只能直接写库 |
| 静默覆盖 | 同版本内容被直接改写，无法发现“来源变了” |
| 不校验标准是否登记 | 可以导入一个根本不存在的标准编号，形成无法追溯的“条文” |
| 无逐行报告 | 出错后无法回答“第几行、哪条、为什么” |

本管道的目标不是“更多功能”，而是**让每一次条文入库都可回放**。

## 30.2 边界（必须坚守）

1. **没有授权文本不得导入**。管道不提供抓取、解析 PDF/Word、自动摘录能力。
2. **不生成条文**。任何“补充一条类似条文”的请求都不在本管道范围内。
3. **不判定合规**。导入成功只代表“系统里有一条带出处的条文”，不代表工程合规。
4. **未核实标准可以入库，但必须带警告**。`strict` 模式下 `verification_state != verified` 会返回 `STANDARD_UNVERIFIED`，且 `AI 条文解释` 页面必须展示免责声明（已实现）。

## 30.3 交付

| 层 | 文件 | 内容 |
|---|---|---|
| Schema | `backend/app/schemas/ai_governance.py` | `ClauseImportIn` 增加 `dry_run/strict/overwrite`；新增 `ClauseImportRowOut`、`ClauseImportReportOut` |
| Service | `backend/app/services/ai_service.py::import_clauses` | 逐行判定、5 种动作、`dry_run`、`strict`、`overwrite`、逐行 `reason/warnings` |
| API | `backend/app/api/ai_governance.py` | `POST /ai/clauses/import` 返回逐行报告（仍仅系统管理员） |
| 脚本 | `scripts/import_standard_clauses.py` | CSV → 校验 → 调用服务 → 打印/落盘报告 |
| 模板 | `scripts/clause_import_template.csv` | 表头 + 占位行（`__` 开头，永不导入） |
| 测试 | `backend/tests/test_v2_clause_import.py` | 7 个用例 |

**无新增表、无迁移**：复用 v1.5 的 `standard_clauses`。

## 30.4 逐行语义

| 动作 | 触发条件 | 是否写库 |
|---|---|---|
| `created` | 同 `(code, clause_no, version)` 不存在 | 是（`dry_run` 否） |
| `skipped` | 已存在且 `checksum` 相同 | 否 |
| `updated` | 已存在、内容变化、`overwrite=True` | 是 |
| `conflict` | 已存在、内容变化、`overwrite=False` | 否，保留原值 |
| `rejected` | 缺字段 / 批内重复 / 标准未登记 / 日期非法 | 否 |

`checksum = sha256("code|clause_no|version|content")`，与 v1.5 一致，因此历史数据无需回填。

拒绝原因（`reason` 前缀即机器可读码）：

- `CLAUSE_INCOMPLETE: 缺少 code/version/content/source_document`
- `DUPLICATE_IN_PAYLOAD: 同一批次内重复的 (code, clause_no, version)`
- `STANDARD_NOT_REGISTERED: 标准未在标准主数据登记`（仅 `strict`）
- `INVALID_EFFECTIVE_DATE: effective_date 必须为 YYYY-MM-DD`
- `CLAUSE_VERSION_CONFLICT: 同版本内容已存在且 overwrite=False`（`conflict` 动作）

警告（不阻断）：`STANDARD_UNVERIFIED: 标准尚未核实，条文不得作为合规依据`（仅 `strict`）。

## 30.5 CSV 约定

```
code,clause_no,title,content,source_document,source_url,version,effective_date
```

- 必需列：`code`、`content`、`source_document`、`version`；
- `code` 以 `__` 开头的行视为模板占位，直接跳过（模板文件自带一行）；
- 编码 `utf-8` 或 `utf-8-sig` 均可（Excel 另存为 CSV 通常是后者）；
- 未知列忽略并打印 `CLAUSE_CSV_WARN`；
- 缺必需列直接退出码 2，不写库。

## 30.6 脚本行为

```bash
cd backend
python ../scripts/import_standard_clauses.py ../scripts/clause_import_template.csv \
    --admin <系统管理员用户名> --dry-run --strict --report /tmp/clause-report.json
```

| 参数 | 作用 |
|---|---|
| `--dry-run` | 只计算，不写库、不写审计；报告里 `dry_run=true` |
| `--strict` | 要求标准已登记；未核实标准给 `STANDARD_UNVERIFIED` 警告 |
| `--overwrite` | 同版本内容变化时覆盖；默认不覆盖，记 `conflict` |
| `--report` | 输出 JSON 报告（含 `csv_line` 回填，便于对回原文件） |

退出码：`0` 无拒绝行；`2` 文件/用户/权限错误；`3` 存在 `rejected` 行（其余行已按规则处理）。

## 30.7 实测（临时 SQLite，真实输出）

```
# 未登记标准 + strict + dry-run
CLAUSE_IMPORT_OK created=0 updated=0 skipped=0 conflict=0 rejected=2 dry_run=True strict=True overwrite=False
CLAUSE_ROW line=2 rejected GB 50300-2013 5.0.1 :: STANDARD_NOT_REGISTERED: 标准未在标准主数据登记，禁止导入条文
EXIT=3

# 非 strict 预演 → 真导 → 重跑
created=2 ... dry_run=True
created=2 ... dry_run=False
created=0 skipped=2 ...

# 登记标准（unverified）+ strict + 内容变化 + 不覆盖
CLAUSE_IMPORT_OK created=0 updated=0 skipped=1 conflict=1 rejected=0 dry_run=False strict=True overwrite=False
CLAUSE_ROW line=2 conflict ... :: CLAUSE_VERSION_CONFLICT: 同版本内容已存在且 overwrite=False
CLAUSE_ROW line=2 warning STANDARD_UNVERIFIED: 标准尚未核实，条文不得作为合规依据
```

数据库核对：2 条记录，`effective_date` 正确解析为 `2014-06-01`，`checksum` 稳定。

## 30.8 测试

`backend/tests/test_v2_clause_import.py`（7 passed）：

1. 逐行报告 + 幂等（二次导入 `skipped`）；
2. `conflict` → `overwrite=True` 后 `updated`，且未覆盖时原文不变；
3. `dry_run` 不落库、不写审计；
4. 单行拒绝不中断整批（缺 source_document / 缺 content / 批内重复 / 非法日期）；
5. `strict` 未登记 → 拒绝；登记未核实 → 通过 + 警告；
6. 非管理员 403 `ADMIN_REQUIRED`；
7. CSV 读取：模板占位行跳过、缺列报错、文件不存在报错。

回归：`test_v15_ai.py` + `test_v2_assist.py` 16 passed；全量后端 **262 passed / 12 skipped**。

## 30.9 兼容性影响（必须知道）

- `POST /ai/clauses/import` 的**顶层计数字段不变**（`created/updated/skipped`），新增 `conflict/rejected/dry_run/rows/note`；
- `ClauseIn` 的 `code/content/source_document/version` 不再做 `min_length=1` 校验，改为服务层逐行拒绝 → 原“整批 422”变为“该行 rejected”，这是**行为变更**，已记入本节；
- `effective_date` 改为字符串接收，服务层解析，非法日期只影响该行；
- 默认 `overwrite=True`，保持 v1.5 覆盖语义；新脚本默认不覆盖（更安全）。

## 30.10 仍未完成

1. **条文库内容仍为空**——本管道不自带任何条文，需要你提供有授权文本的 CSV；
2. 无 PDF/Word/在线标准库解析（有意不做，避免自动摘录出错且不可追溯）；
3. 无条文版本生效/失效的自动治理（`effective_date` 只记录，不参与校验）；
4. 无“条文—模板字段”强制关联（`templates.standard_id` 仍可空）；
5. 无导入前的重复语义检测（同内容不同 clause_no 视为两条）；
6. `source_url` 未做可达性校验（离线环境无法验证）。

## 30.11 使用建议

1. 先按标准逐部整理 CSV，**一个标准一个文件**，便于定位问题；
2. 先 `--dry-run --strict` 看 `rejected` 与 `warning`；
3. 确认后再去掉 `--dry-run`；
4. 内容修订用 `--overwrite`，并保留报告 JSON 作为变更证据；
5. 标准未核实期间，对外一律使用“原文摘录，不构成合规结论”的表述（系统已内置 disclaimer）。
