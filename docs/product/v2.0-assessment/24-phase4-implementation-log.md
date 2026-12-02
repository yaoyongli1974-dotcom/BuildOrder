# 24 · Phase 4 实施记录：质量验收与审核协同

> 分支 `phase4/quality-approval`，起点 master `c2faddb`（含 Phase 3）。本阶段让资料“可验收、可审核、可整改、可签认”。

## 24.1 交付范围

| 类别 | 内容 |
|---|---|
| 迁移 | `c5d6e7f8a9b0_v2_0_4_quality_approval.py`（down_revision `b4c5d6e7f8a9`） |
| 新表 | `inspection_batches`、`material_records`、`test_records`、`acceptance_records`、`approval_tasks`、`approval_records`、`signature_records` |
| 扩列 | `documents.stale_review`（Boolean，默认 false） |
| Service | `quality_record_service`、`approval_service` |
| API | `api/quality_records.py`（14 端点）、`api/approvals.py`（8 端点） |
| 前端 | `api/qualityRecords.ts`、`pages/QualityRecords.tsx`、`pages/Approvals.tsx`、`pages/DocumentApprovals.tsx`、DocumentEditor 入口、路由与菜单 |
| 测试 | `tests/test_v2_quality_approval.py` 9 用例 |

## 24.2 质量台账（四类实体 + 双模设计）

四类实体都遵循“**实体记录 + 资料文件**”双模：实体承载结构化结论（可统计、可阻塞、可追溯），资料文件承载法定表格（PDF/表格）。二者用 `source_document_id` 单向引用，**删资料不级联删实体**（保留质量台账完整性），但删除资料前会受 Phase 3 的 `required` 关联阻断约束。

| 表 | 关键字段 | 说明 |
|---|---|---|
| `inspection_batches` | node_id、subitem_code、batch_no、quantity、unit、inspection_date、conclusion、conclusion_by、concluded_at、source_document_id | `batch_no` 自动 `IB-{n:03d}`；`conclusion ∈ pass/fail/na` |
| `material_records` | material_code/name、batch_no、supplier、arrival_date、certificate_no、recheck_required、recheck_result、node_id、source_document_id | `recheck_result ∈ pending/qualified/unqualified/na` |
| `test_records` | test_type、specimen_no、commissioned_at、reported_at、result、lab_name、node_id、material_record_id、source_document_id | `material_record_id` 必须同项目 |
| `acceptance_records` | inspection_batch_id、acceptance_type、conclusion、accepted_by、accepted_at、source_document_id | `acceptance_type ∈ subitem/branch/unit` |

`GET /projects/{id}/quality-records/summary` 返回 `inspection_batches`/`materials`/`tests`/`acceptances` 四组 total 与分布。

## 24.3 审核链（四步 + 轮次 + 版本锚定）

固定角色链（`approval_service.CHAIN`）：

1. `self_check` 编制自检
2. `project_review` 项目技术负责人
3. `supervisor` 监理
4. `client` 建设代表

提交时可自定义步骤（`steps: [{role, assignee_id}]`），但约束：

- 只有 `status=completed` 的资料可提交（409 `DOCUMENT_NOT_SUBMITTABLE`）；
- 已在审核中再提交 409 `DOCUMENT_ALREADY_SUBMITTED`；
- 重复角色 422 `DUPLICATE_APPROVAL_STEP`；
- **自审禁止**：非 `self_check` 步骤指派给编制人 → 403 `SELF_REVIEW_FORBIDDEN`；
- `self_check` 未指定受理人时默认指派给资料编制人；
- `round = 当前最大轮次 + 1`，唯一约束 `(document_id, step_no, round)` 防并发重复建任务。

状态流转：

```
document.status:      completed ──submit──▶ reviewing ──全通过──▶ approved
                          ▲                    │
                          └──── returned ◀─────┘（退回）
workflow_state:       submitted ─▶ reviewing ─▶ approved / returned / withdrawn
```

- 退回：当前任务置 `returned`，本轮其余任务置 `cancelled`，资料回到 `editing`；重提时 `round+1`；
- 越序审批 409 `APPROVAL_OUT_OF_ORDER`；非受理人 403 `APPROVAL_NOT_ASSIGNEE`；
- **版本锚定**：审核期间若资料被保存（`workflow_state ∈ submitted/reviewing/approved`），`documents.stale_review=True`，后续任何 `decide` 返回 409 `REVIEW_STALE_VERSION`，必须先撤回或重新提交。

## 24.4 签认（业务确认，非法定电子签章）

`signature_records` 记录 `signer_id/signer_role/signer_name/signed_at/signature_kind/evidence/revoked_at/revoke_reason`。

- 仅 `status=approved && workflow_state=approved` 可签认（409 `DOCUMENT_NOT_APPROVED`）；
- 编制人不能自签（403 `SELF_SIGN_FORBIDDEN`）；
- 同一资料版本已有未作废签认 409 `SIGNATURE_EXISTS`；
- `signature_kind` 固定 `business_confirm`，**不是**电子签名、不是电子签章、不产生法律效力；
- 作废需签认人本人或管理者，已作废再作废 409 `SIGNATURE_ALREADY_REVOKED`，作废留痕（`revoked_at`/`revoke_reason`）。

## 24.5 本阶段修复的真实缺陷

| # | 缺陷 | 影响 | 处理 |
|---|---|---|---|
| 1 | `models/quality.py` 从 `app.core.base` 导入 `Base` | 导入即崩 | 改从 `app.core.database` 导入 |
| 2 | 迁移 `_columns()` 的 `created_at/updated_at` 可空且缺 `ix_*_created_at` | `alembic check` 报 21 项差异，CI 阻断 | 改为 `nullable=False` 并在 7 张表建/删 `created_at` 索引 |
| 3 | `submit` 显式传入 steps 时未给 `self_check` 默认受理人 | 审核链首步无人可办 | 构造 steps 时按角色补默认编制人 |
| 4 | 退回分支未 `flush` 就查询活跃任务 | 把“已退回”任务自己也取消，取消数偏多 | 查询前 `db.flush()` |
| 5 | `RevokeSignatureIn.reason` 必填 | 重复作废返回 422 而非 409，语义错位 | 改为可选（默认空串） |
| 6 | 签认接口默认 200 | 创建类资源语义不清 | 显式 `status_code=201` |

## 24.6 验证结果（真实输出）

| 检查 | 结果 |
|---|---|
| 迁移往返（SQLite） | `upgrade → downgrade -1 → upgrade head` 成功，`MIG_OK` |
| `alembic check` | `No new upgrade operations detected.` |
| Phase 4 用例 | **9 passed**（17.33s） |
| 全量后端 | **239 passed, 12 skipped**（314.39s） |
| 前端 | typecheck / eslint / `npm run test` 见文末追加 |

## 24.7 已知未完成

1. **签认无 CA/时间戳/证书链**：只有业务确认记录，未做电子签名（这也是合规要求：未取得资质不得宣称）。
2. **整改单未成实体**：退回仅记录 `comment`，无“整改通知—整改回复—复查”三段式单据。
3. **审核链不可按项目/企业配置**：固定四角色，未支持企业自定义模板。
4. **无并发双审压测**：唯一约束与状态判断可防重，但未写并发用例。
5. **质量台账与计划项未强关联**：检验批/材料/试验未回写 `plan_item_id`，完整性检查目前只认 `documents.plan_item_id`。
6. **前端页面无组件测试**：仅 typecheck/eslint/现有 97 tests 回归。

## 24.8 对 Phase 5 的输入

- `documents.workflow_state` 的 `approved` 状态可作为“可组卷”的前置条件；
- `signature_records` 可作为卷内“已签认”标记来源；
- `stale_review` 机制可直接复用到“归档后资料被修改需重新审核”；
- `quality_records.summary` 可作为台账“验收完成率”的数据源。
