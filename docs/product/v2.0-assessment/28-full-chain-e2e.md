# 28 · 业务全链 E2E 验证记录

> 本文记录一条**真实贯通四条闭环**的自动化用例。它回答的是 v2.0 评估里最大的一个质疑：四条闭环是不是只在文档里成立。

## 28.1 这条用例证明什么、不证明什么

| 证明 | 不证明 |
|---|---|
| 七类业务对象在同一数据库内真实串联：标准 → 目录 → 结构 → 计划 → 资料 → 审核 → 组卷 → 移交 | 浏览器 UI 的交互正确性（前端仍是组件级测试） |
| 每一环的权限校验真实生效（编制人不能自审、非受理人不能决策） | 真实支付、真实 AI 账单、独立 PG 灾备 |
| 自动填充只写事实字段，不写检测结论 | 地区标准的法定效力（所有标准仍为 `unverified`） |
| 台账完成率、缺项数、卷内目录、交付包 manifest 与数据库状态一致 | 大体量性能（4 个计划项，非 150+） |
| 版本漂移会阻断审核，撤回后可重提并进入第 2 轮 | 多用户并发审核（单人串行通过四步） |

## 28.2 用例一：从建工程到移交档案馆

文件：`backend/tests/test_v2_full_chain.py::test_full_chain_from_project_to_archive_handover`

| 步骤 | 操作 | 关键断言 |
|---|---|---|
| 1 | 注册管理员，建工程（`region_code=610000`、`professional_category=房屋建筑`、建设/施工/监理单位） | 201，工程归属当前用户 |
| 2 | 建标准 `GB 50300-2013`，标记 `verification_state=unverified` | 状态为 `draft`、`unverified`（不冒充已核实） |
| 3 | 建标准包 `SS-CHAIN` 并发布 | `published` |
| 4 | 建目录 `CT-CHAIN`（C1/C2，`required_qty=1`，`default_template_code=TPL-CHAIN`）并发布 | 允许发布（已关联标准） |
| 5 | 工程绑定标准包 + 应用目录 | 生成 2 个资料目录节点，`required_qty` 透传 |
| 6 | 建结构 `1#楼`(unit) → `一层`(floor) | 树形父子关系正确 |
| 7 | 生成资料计划（`mode=commit`） | 2 目录 × 2 部位 = **4 个计划项** |
| 8 | 建模板 `TPL-CHAIN`：`plan_category_code`/`plan_location_name` 走 autoFill，`inspection_conclusion` 为普通字段 | 模板发布，版本可用 |
| 9 | 4 个计划项逐个 `:create-document` | 201；自动填充得到正确目录编码与部位名；**`inspection_conclusion` 为空** |
| 10 | 4 份资料置 `completed` 后提交四步审核（自检 / 项目技术负责人 / 监理 / 建设代表） | 提交成功，第 1 步 `in_progress`，其余 `pending` |
| 11 | 逐步 `decide=approved`（自检用编制人，其余用受理人） | 最后一步后资料 `approved`、`workflow_state=approved`、4 条审核记录 |
| 12 | 复核计划项与个人待办 | 4 个计划项全 `approved` 且都回写了 `document_id`；`/me/tasks`、`/me/approvals` 为空 |
| 13 | 查台账 | `total=4`、`done=4`、`completion_rate=1.0`；缺项 `total=0` |
| 14 | 跑完整性检查 | `error_count=0`，剩余问题最多是 `unscheduled_document`（info 级） |
| 15 | 建卷 `竣工交付卷一`（`category=completion`） | 自动档号 `VOL-001`，状态 `draft` |
| 16 | 4 份资料入卷，档号 `JG-001..004` | `order_no` 递增；`document_version_id` 已固化 |
| 17 | 对同一计划项再次 `:create-document` | 409 `PLAN_ITEM_HAS_DOCUMENT`（不会重复生成） |
| 18 | 锁定卷 → 导出交付包 | zip 内 `manifest.json`：`volume.volume_no=VOL-001`、`status=locked`、`items=4`；`volume-index.csv` 含档号列、5 行（表头 + 4 条） |
| 19 | 移交（`handover_to=示例城建档案馆`，附回执编号） | 状态 `handed_over`，移交信息落库 |
| 20 | 移交后再改卷名 / 再加卷内资料 | 均 409 `VOLUME_HANDED_OVER`（只读锁定生效） |
| 21 | 查归档汇总 | `volumes=1`、`items=4`、`by_status.handed_over=1` |

## 28.3 用例二：版本漂移阻断审核

文件：`backend/tests/test_v2_full_chain.py::test_full_chain_stops_at_review_when_version_drifts`

1. 建资料、置 `completed`、提交两步审核（自检 + 项目技术负责人）；
2. 审核期间调用 `POST /documents/{id}/save` 修改内容；
3. 断言 `GET /documents/{id}/approvals` 的 `stale_review=true`；
4. 受理人 `decide` → **409 `REVIEW_STALE_VERSION`**（版本已变，不能按旧版本签字）；
5. 提交人撤回 → `workflow_state=withdrawn`；
6. 重新置 `completed` 并提交 → 进入 **round 2**。

## 28.4 调试中修正的两个错误假设

| 假设 | 实际契约 | 处理 |
|---|---|---|
| `GET /documents/{id}` 返回 `plan_item_id` | `DocumentOut` 无此字段 | 改从 `GET /plans/{plan_id}/items` 验证计划项与资料的绑定 |
| 同上返回 `workflow_state` / `stale_review` | 仅 `status`/`version` 等基础字段 | 改从 `GET /documents/{id}/approvals` 取 `document_status`/`workflow_state`/`stale_review`/`round` |

这两处不是产品缺陷，是测试一开始按“想当然的响应结构”写；修的是测试，不是接口。

## 28.5 运行方式

```bash
cd backend
.venv/bin/python -m pytest tests/test_v2_full_chain.py -q
```

结果：**2 passed**（约 12s）。全量后端：**255 passed / 12 skipped**。

## 28.6 仍然没有证明的部分

1. **浏览器层**：`frontend/e2e/smoke.spec.ts` 仍是 `page.route` 打桩的渲染冒烟；真正的“点页面走完流程”需要 CI 额外起 uvicorn + SQLite 并让 preview 代理到后端，属独立工程。
2. **合法性与效力**：全链用例里的标准全部 `unverified`，签认是 `business_confirm`，明确不具电子签章效力。
3. **规模**：4 个计划项，未覆盖 150+ 项的性能与分页。
4. **并发**：审核串行通过，未覆盖两人同时决策同一任务的竞态（该场景由 `uq_approval_task_step` 与状态检查兜底，但没有端到端用例）。

## 28.7 结论

四条闭环在**数据、权限、状态机、导出**四个维度上是真实闭合的，不再只是文档描述。这条用例的价值在于：任何一环被后续改动破坏，CI 会直接失败。
