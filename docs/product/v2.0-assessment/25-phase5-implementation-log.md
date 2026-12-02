# 25 · Phase 5 实施记录：资料台账与竣工交付

> 分支 `phase5/ledger-archive`，起点 `24b7956`（= master，含 Phase 4 全部代码）。本阶段把“计划项—资料—审核—组卷—移交”接成可交付的出口。

## 25.1 本阶段交付

| 类别 | 内容 |
|---|---|
| 迁移 | `d6e7f8a9b0c1_v2_0_5_archive.py`（down_revision `c5d6e7f8a9b0`） |
| 数据模型 | `archive_volumes`、`archive_items`（含 `title_snapshot`/`version_snapshot`） |
| Service | `ledger_service`（台账/矩阵/缺项/CSV）、`archive_service`（卷 CRUD/卷内目录/锁定/移交/导出） |
| API | `api/ledger.py`（3 端点）、`api/archive.py`（13 端点） |
| 测试 | `tests/test_v2_ledger_archive.py` 6 用例 |

## 25.2 台账口径（与计划对齐）

台账**不是**资料列表的另一种排序，而是“计划项 × 部位”的完成矩阵。

- 数据源是 `document_plan_items`，不是 `documents`；
- 未指定 `plan_id` 时，默认取项目**当前活动计划**（`status='active'` 且 version 最大），保证台账口径稳定；
- 完成判定：计划项 `status ∈ {approved, waived, not_applicable}`。资料 `completed` 但未审核**不算完成**（这是与 v1.x 工作台“待办由资料状态反推”的关键差异）；
- `summary.completion_rate = done / total`，`overdue = due_date < today 且未完成`；
- `matrix` 为 `{locations[], categories[{code,name,cells{location:{total,done,statuses}},total,done}]}`，前端渲染“目录 × 部位”矩阵。

缺项导出：`GET /projects/{id}/ledger/missing`（JSON）与 `.../missing.csv`（UTF-8 BOM，Excel 直接可读），列为：目录编码/资料名称/施工部位/应做份数/状态/来源/负责人/截止日期/是否逾期。

## 25.3 组卷语义

| 规则 | 实现 |
|---|---|
| 卷号唯一 | `uq_archive_volume_no(project_id, volume_no)`；未传自动 `VOL-{n:03d}` |
| 只有通过审核的资料能进卷 | `document.status ∈ {approved, archived}`，否则 409 `DOCUMENT_NOT_APPROVED_FOR_ARCHIVE` |
| 档号项目内唯一 | 非空 `archive_code` 在项目内唯一，冲突 409 `ARCHIVE_CODE_EXISTS` |
| 归档锁定版本 | 入卷时固化 `document_version_id`、`version_snapshot`、`title_snapshot`，后续资料改版不影响已归档卷内目录 |
| 同一资料可多卷 | 唯一约束是 `(volume_id, document_id, archive_code)`，正本/副本以档号区分 |
| 状态机 | `draft → locked → handed_over`；`draft` 才能增删改，`locked` 只能移交/导出，`handed_over` 全只读 |
| 锁定前置 | 卷非空（422 `EMPTY_VOLUME`）、卷内资料全部通过审核（409 `VOLUME_HAS_UNAPPROVED` + `details.document_ids`） |
| 移交 | 仅 `locked` 可移交（409 `VOLUME_NOT_LOCKED`），记录接收单位、时间、证据 |
| 排序 | `:reorder` 要求提交的 `item_ids` 与卷内集合完全一致，否则 400 `INVALID_ITEM_ORDER` |

## 25.4 交付包导出

`GET /projects/{id}/archive-volumes/{vid}/export` 返回 zip，内含：

1. `manifest.json`：`{volume:{volume_no,title,category,status,handover_to,handover_at,project_id,item_count,generated_at}, items:[{order_no,archive_code,title,version,document_id,document_version_id,document_status}]}`；
2. `volume-index.csv`：卷内目录（序号/档号/资料名称/版本/资料状态/备注，UTF-8 BOM）。

下载文件名固定为 ASCII `archive-volume.zip`（中文文件名会在 `Content-Disposition` 触发 latin-1 编码错误）。

**边界**：本阶段导出的是“卷内目录 + manifest”，不是完整 PDF 合卷。合卷排版（封面、脊背、页码连续）留待 Phase 6 与打印模板一起做。

## 25.5 本阶段修复的真实缺陷

| # | 缺陷 | 影响 | 处理 |
|---|---|---|---|
| 1 | 台账未传 `plan_id` 时 `summary.plan_id` 为空 | 前端无法显示口径，矩阵无归属 | 默认取项目当前活动计划 |
| 2 | 审核通过后计划项状态不同步 | 资料已 approved，台账仍算“未完成” | `approval_service.decide` 同步 `DocumentPlanItem.status`（通过→`approved`，退回→`in_progress`，已豁免则跳过） |
| 3 | `Content-Disposition` 中文文件名 | 导出 500 `UnicodeEncodeError` | 固定 ASCII 文件名 |
| 4 | 导出 manifest 为扁平结构 | 与卷内目录契约不一致 | 改为 `{volume, items}` 嵌套 |

第 2 项是跨阶段集成缺陷：Phase 4 只改了资料状态，Phase 5 的台账口径立刻暴露出来。这类“阶段交界处”的问题在 Phase 6 仍需重点回归。

## 25.6 验证结果（真实输出）

| 检查 | 命令 | 结果 |
|---|---|---|
| 迁移往返 | `alembic upgrade head → downgrade -1 → upgrade head`（SQLite） | 成功，`c5d6e7f8a9b0 → d6e7f8a9b0c1` |
| 迁移一致性 | `alembic check` | `No new upgrade operations detected.` |
| Phase 5 用例 | `pytest tests/test_v2_ledger_archive.py` | **6 passed**（10.66s） |
| 全量后端 | `pytest` | **245 passed, 12 skipped**（321.49s） |

## 25.7 已知未完成

1. **PDF 合卷**：仅有 zip + 目录 + manifest，无封面/脊背/连续页码。
2. **电子档案移交标准**：未对接城建档案馆的 XML 移交格式（`GB/T 18894` 类），当前 `handover_evidence` 只是自由 JSON。
3. **矩阵视图仅两级**：目录 × 部位，未支持“分部→子分部→分项”三级折叠。
4. **缺项导出仅 CSV**：未提供 Excel 多 sheet（按分部）。
5. **无卷模板**：每次建卷手工选题名与类别，未提供“按分部自动建卷”。
6. **权限粒度**：卷级未做“仅本卷责任人可编辑”，沿用项目角色。

## 25.8 对 Phase 6 的输入

- 台账口径（计划项为准）已成为全系统统一完成率来源，Phase 6 的“项目交付看板”必须复用同一口径，不得另算；
- 组卷的版本固化（`document_version_id`）为 Phase 6 的“归档快照/只读副本”提供基础；
- 导出管道的 zip 生成可扩展为 PDF 合卷，但需处理中文字体嵌入与分页；
- `handover_evidence` 的 JSON 结构需在 Phase 6 定型为可校验 schema，否则移交证据不可审计。
