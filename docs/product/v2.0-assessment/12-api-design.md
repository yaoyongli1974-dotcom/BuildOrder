# 12 · API 设计与兼容矩阵

## 12.1 总原则

| 原则 | 说明 |
|---|---|
| 前缀不变 | 全部挂 `/api/v1`，不引入 `/v2` |
| 旧端点不变 | 现有路径、方法、请求/响应字段不变（只允许**新增可选字段**） |
| 增量端点 | 新资源用新路径（`/plans`、`/processes`、`/approvals`、`/archive-volumes`） |
| 认证一致 | 沿用 Cookie 会话 + `current_user` 依赖，不新增鉴权机制 |
| 权限一致 | 复用 `permission.check_project_access/check_project_writable`；新增 `business_role` 只做**叠加限制**，不替代 |
| 幂等 | 所有生成类 POST 支持 `Idempotency-Key` 头；重复请求返回首次结果 |
| 错误格式 | 沿用 FastAPI `HTTPException(detail={"code":..., "message":..., "context":...})` 约定 |

## 12.2 现有 API 兼容矩阵

| 资源 | 现有端点（示例） | v2.0 变化 | 兼容性 |
|---|---|---|---|
| 认证 | `POST /auth/login`、`/auth/register`、`/auth/refresh`、`/auth/logout`、`GET /auth/me` | 无 | ✅ |
| 组织 | `/organizations`、`/organizations/{id}/members`、邀请 | 成员对象**新增可选** `business_role` | ✅ 向后兼容 |
| 项目 | `/projects` CRUD、`/projects/{id}/archive` | 响应**新增可选** `region_code`/`professional_category`/`standard_set_id` | ✅ |
| 结构 | `/projects/{id}/structure`（树）、节点 CRUD、排序 | 节点响应新增 `attributes`/`path`/`archived`；`node_type` 校验收紧为“警告+可选强制” | ⚠️ 见 12.3 |
| 模板 | `/templates`、`/templates/{id}/versions`、发布/归档 | 模板响应新增可选 `standard_id` | ✅ |
| 模板审核 | `/templates/{id}/reviews`、`/reviews/*` | **不改**，仅在 UI 上重命名 | ✅ |
| 资料 | `/documents` 创建/列表/详情/保存/删除/批量、`/documents/{id}/versions|restore|migrate` | 创建支持**可选** `plan_item_id`；响应新增 `workflow_state`/`stage`/`doc_date` | ✅ |
| 附件 | `/documents/{id}/attachments` | 新增可选 `attachment_kind` | ✅ |
| 导出 | `/documents/{id}/export/*`、`/projects/{id}/export-batches` | 不变 | ✅ |
| 质量 | `/projects/{id}/quality/run|issues|resolve` | `rule_code` 新增取值，不改接口 | ✅ |
| 目录 | `/catalogs`、`/projects/{id}/catalog/apply` | 目录节点新增 `required_qty` 等，响应扩展 | ✅ |
| 生成 | `/projects/{id}/generation-jobs` | 不变（保留为“手工批量”） | ✅ |
| 工作台 | `/projects/{id}/workbench` | 响应**新增可选** `plan_summary`/`my_tasks` | ✅ |
| 商业 | `/commerce/*`、`/billing/*` | **不改** | ✅ |
| AI | `/ai/*`、资料 AI 建议 | **不改**（P6 再加新端点） | ✅ |
| 运维 | `/ops/*`、`/admin/analytics` | 新增标准/目录上架端点 | ✅ |

### 12.3 唯一需要“收紧”的地方（结构节点）

`node_type` 目前是自由字符串。v2 目标：

- **读**：任何值都返回（含 `legacy`），不报错；
- **写**：校验父节点类型与目标类型的合法组合，非法时返回 `400 STRUCTURE_NODE_TYPE_INVALID`；
- **兼容开关**：环境变量 `STRUCTURE_NODE_STRICT=false` 时降级为告警（P1 灰度期默认 false，P3 默认 true）；
- 旧数据的非法节点在响应中带 `"legacy": true`，前端展示“待归类”，不阻断。

## 12.4 新增端点清单

### 标准（P1）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/v1/standards` | 登录 | 分页/按 code/region/professional 筛选 |
| GET | `/api/v1/standards/{id}` | 登录 | 含 versions |
| POST | `/api/v1/standards` | system_admin | 创建（`verification_state` 默认 `unverified`） |
| PATCH | `/api/v1/standards/{id}` | system_admin | 更新 |
| POST | `/api/v1/standards/{id}/versions` | system_admin | 新增版本 |
| GET | `/api/v1/standard-sets` | 登录 | 标准包列表 |
| POST | `/api/v1/standard-sets` | system_admin | 创建标准包（含 members） |
| GET | `/api/v1/projects/{id}/standard-set` | read | 当前选用 |
| PUT | `/api/v1/projects/{id}/standard-set` | owner | 选用/切换（切换需 `reason`，记录审计） |

### 计划（P2）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/api/v1/projects/{id}/plans:generate` | editor+ | `{standard_set_id, mode:"preview"|"commit", scope:{node_ids?, categories?}}`；`Idempotency-Key` 必需 |
| GET | `/api/v1/projects/{id}/plans` | read | 计划版本列表 |
| GET | `/api/v1/projects/{id}/plans/{plan_id}` | read | 计划详情 + 汇总 |
| GET | `/api/v1/plans/{plan_id}/items` | read | 分页筛选：`professional/branch/node/status/owner/due_before/keyword` |
| PATCH | `/api/v1/plans/{plan_id}/items/{item_id}` | editor+ | 修改 `due_date/owner_id/required_qty/status`，**必须** `reason` |
| POST | `/api/v1/plans/{plan_id}/items/{item_id}:waive` | reviewer+ | 豁免，`reason` 必填 |
| POST | `/api/v1/plans/{plan_id}/items/{item_id}:create-document` | editor+ | 由计划项生成资料（选模板版本、自动填充） |
| GET | `/api/v1/projects/{id}/plans/summary` | read | `group_by=professional|branch|node|owner|status` |
| GET | `/api/v1/projects/{id}/plans/change-logs` | read | 变更审计 |

### 工序（P2）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET/POST | `/api/v1/projects/{id}/processes` | read / editor+ | 列表（按部位/状态）/创建 |
| GET/PATCH/DELETE | `/api/v1/processes/{id}` | read / editor+ / owner | — |
| POST | `/api/v1/processes/{id}:start` | editor+ | 前置校验；`{force?, reason?}` |
| POST | `/api/v1/processes/{id}:finish` | editor+ | 触发 `on_finish` 规则 |
| POST | `/api/v1/processes/{id}:block` | editor+ | `{reason}` 必填 |
| GET | `/api/v1/processes/{id}/documents` | read | 应产生/已产生资料 |
| GET/POST/PATCH | `/api/v1/admin/process-rules` | system_admin | 规则维护 |
| GET | `/api/v1/projects/{id}/tasks` | read | 我的任务（`owner=me`、状态、到期） |

### 关联与完整性（P3）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/v1/documents/{id}/relations` | read | 返回双向关系 |
| POST | `/api/v1/documents/{id}/relations` | editor+ | `{target_document_id, relation_code, required, meta}` |
| DELETE | `/api/v1/documents/{id}/relations/{relation_id}` | editor+ | 解除（审计） |
| GET | `/api/v1/projects/{id}/completeness` | read | `scope=project|branch|node`；返回缺项/冲突/计划外 |
| POST | `/api/v1/projects/{id}/completeness:recheck` | editor+ | 重新计算（写 QualityRun） |

### 验收（P4）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET/POST | `/api/v1/projects/{id}/inspection-batches` | read / editor+ | — |
| POST | `/api/v1/inspection-batches/{id}:accept` | reviewer+ | `{conclusion, comment}` |
| GET/POST | `/api/v1/projects/{id}/materials` | read / editor+ | 材料进场/复验 |
| POST | `/api/v1/materials/{id}:recheck` | reviewer+ | 记录复验结果 |
| GET/POST | `/api/v1/projects/{id}/tests` | read / editor+ | 试验委托/报告 |

### 审核与签认（P4）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/api/v1/documents/{id}:submit` | editor+ | 校验关联/完整性，创建任务链 |
| POST | `/api/v1/documents/{id}:withdraw` | editor+ | 仅未接单 |
| GET | `/api/v1/approvals/tasks` | read（仅自己的） | `status/step_role/project_id` |
| POST | `/api/v1/approvals/tasks/{id}:claim` | reviewer+ | 接单 |
| POST | `/api/v1/approvals/tasks/{id}:decide` | 任务受派人 | `{decision:"approved"|"returned", comment}` |
| GET | `/api/v1/documents/{id}/approvals` | read | 历史（round 分组） |
| POST | `/api/v1/documents/{id}:sign` | reviewer+ | `{signature_kind:"business_confirm", note}` |
| POST | `/api/v1/signatures/{id}:revoke` | owner | `{reason}` 必填 |

### 台账与归档（P5）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/v1/projects/{id}/ledger` | read | `group_by=branch|node|owner|status`，返回分页 + 汇总 |
| GET | `/api/v1/projects/{id}/ledger/export` | export | XLSX |
| GET/POST | `/api/v1/projects/{id}/archive-volumes` | read / owner | 卷列表 / 创建（`title`, `category`, `document_ids[]`） |
| PATCH | `/api/v1/archive-volumes/{id}` | owner | 标题、排序 |
| POST | `/api/v1/archive-volumes/{id}/items` | owner | 加入资料（校验已通过） |
| DELETE | `/api/v1/archive-volumes/{id}/items/{item_id}` | owner | 移除（锁定后禁止） |
| POST | `/api/v1/archive-volumes/{id}:lock` | owner | 锁定 + 生成卷内目录 |
| POST | `/api/v1/archive-volumes/{id}:export` | export | 生成交付包（PDF 合并 + 卷内目录 + manifest） |
| POST | `/api/v1/archive-volumes/{id}:handover` | owner | `{handover_to, evidence}` → 只读 |

## 12.5 请求/响应示例

### 生成计划

```http
POST /api/v1/projects/prj_01/plans:generate
Idempotency-Key: 7f3c2a1e-plan-v1
Content-Type: application/json

{"standard_set_id": "ss_shaanxi_fangjian_2025", "mode": "preview",
 "scope": {"node_ids": ["node_1"], "professional": "土建"}}
```

```json
{
  "plan_id": null,
  "mode": "preview",
  "summary": {"total": 218, "create": 186, "existing": 32, "conflict": 0, "waived": 0},
  "items": [
    {"category_code": "04.02.01", "category_name": "钢筋原材检验批",
     "node_path": "/1#楼/2F/柱", "required_qty": 1, "template_code": "TPL-MAT-REBAR",
     "clause_refs": ["DB 61/T 5121-2025 5.3.2"], "source": "standard"}
  ],
  "warnings": [{"code": "RULE_NO_MATCH", "message": "2 个目录节点无模板绑定"}]
}
```

### 退回

```http
POST /api/v1/approvals/tasks/task_09:decide
{"decision": "returned", "comment": "检验批容量与现场不符，请核对轴线范围后重报"}
```

```json
{"task_id": "task_09", "status": "returned", "document": {"id": "doc_7", "status": "editing", "workflow_state": "returned"}, "round": 2}
```

## 12.6 权限与租户校验链（统一伪码）

```python
def require(project_id, capability, business_role=None):
    project = get_or_404(project_id)            # 不存在 → 404（不泄露）
    check_project_access(db, user, project, capability)   # 复用现有
    if business_role and not has_business_role(user, project, business_role):
        raise 403("BUSINESS_ROLE_REQUIRED")
    if capability in WRITE_CAPS:
        check_project_writable(project)          # 归档只读
    return project
```

## 12.7 错误码表（新增部分）

| code | HTTP | 场景 |
|---|---|---|
| `STANDARD_SET_REQUIRED` | 400 | 未选标准包即生成计划 |
| `STANDARD_SET_EMPTY` | 400 | 标准包无目录/模板 |
| `STRUCTURE_EMPTY` | 400 | 结构树为空 |
| `STRUCTURE_NODE_TYPE_INVALID` | 400 | 非法节点类型组合 |
| `PLAN_ITEM_IMMUTABLE` | 409 | 计划项已关联已通过资料仍改必填数量 |
| `PLAN_CHANGE_REASON_REQUIRED` | 400 | 调整无 reason |
| `PROCESS_BLOCKED` | 409 | 前置工序未完成 |
| `PROCESS_DEPENDENCY_CYCLE` | 409 | 工序依赖成环 |
| `RELATION_CYCLE` | 409 | 资料前置关系成环 |
| `RELATION_CROSS_PROJECT` | 400/404 | 跨项目关联 |
| `SELF_APPROVAL_FORBIDDEN` | 403 | 自审自签 |
| `REVIEW_STALE_VERSION` | 409 | 送审后版本漂移 |
| `ARCHIVE_INCLUDES_UNAPPROVED` | 400 | 组卷含未通过资料 |
| `VOLUME_LOCKED` | 409 | 卷已锁定仍修改 |
| `SIGNATURE_REVOKE_FORBIDDEN` | 403 | 无权限作废签认 |

## 12.8 分页/筛选/排序约定

沿用现有：`?page=1&page_size=20`，响应 `{items, total, page, page_size}`。新增端点必须支持 `sort=field`（白名单），禁止任意字段排序（防注入与慢查询）。

## 12.9 API 版本与弃用策略

- 不引入 `/v2`；
- 若某字段语义变更，新增字段并在 6 个月内保留旧字段；
- 弃用通过 `Deprecation`/`Sunset` 响应头标注，不直接删除；
- **支付/财务/AI 计费端点永不复用为业务端点**。
