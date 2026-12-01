# 筑序 API 清单（v1.4）

- 根路径：`/api/v1`（由 `API_PREFIX` 配置），健康检查 `/health` 不带前缀。
- 认证：除注册、登录、健康检查、文档页面外，全部接口需要 `Authorization: Bearer <access_token>`。
- 角色：`system_admin`（系统管理）、项目内 `owner` / `editor` / `viewer`；归档项目只读。
- 错误格式：`{"error":{"code":"...","message":"...","details":...,"request_id":"...","status_code":422}}`。
- 分页响应：`{"items":[...],"total":N,"page":1,"page_size":20,"pages":M}`；`page>=1`、`1<=page_size<=200`。
- 完整机器可读描述见运行中的 `/docs`、`/redoc`、`/openapi.json`。

## 运维

| 方法 | 路径 | 说明 | 认证 |
| --- | --- | --- | --- |
| GET | `/health` | 健康检查（执行 `SELECT 1`） | 否 |
| GET | `/` | 服务信息 | 否 |
| GET | `/docs` `/redoc` `/openapi.json` | 接口文档 | 否 |

## 认证 `/api/v1/auth`

| 方法 | 路径 | 请求体 | 说明 |
| --- | --- | --- | --- |
| POST | `/auth/register` | `{email,username,password,full_name?}` | 注册；密码 8-128 位；**首个注册用户自动成为 system_admin** |
| POST | `/auth/login` | `{username,password}` | 返回 `{access_token,refresh_token,token_type,expires_in}` |
| POST | `/auth/refresh` | `{refresh_token}` | 刷新令牌并轮换旧令牌 |
| POST | `/auth/logout` | — | 撤销刷新令牌（需 Bearer） |
| GET | `/auth/me` | — | 当前用户信息 |

## 工程项目 `/api/v1/projects`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| GET | `/projects` | 项目列表；支持 `search`、`status`、分页；非管理员仅见自己参与的项目 | 登录 |
| POST | `/projects` | 创建项目；`code` 唯一；自动把创建者设为 `owner` | 登录 |
| GET | `/projects/{project_id}` | 项目详情 | 项目成员 |
| PATCH | `/projects/{project_id}` | 修改基本信息；`change_reason` 记入审计 | `editor` |
| POST | `/projects/{project_id}/archive` | 归档（转只读） | `owner` |
| POST | `/projects/{project_id}/unarchive` | 解除归档 | `system_admin` |
| DELETE | `/projects/{project_id}` | 删除项目；项目下存在资料时返回 409 | `owner` |
| GET | `/projects/{project_id}/members` | 成员列表 | 项目成员 |
| POST | `/projects/{project_id}/members` | 添加成员 `{user_id,role}` | `owner` |
| PATCH | `/projects/{project_id}/members/{member_id}` | 修改角色；最后一个 `owner` 不可降级 | `owner` |
| DELETE | `/projects/{project_id}/members/{member_id}` | 移除成员；最后一个 `owner` 不可移除 | `owner` |

## 工程结构 `/api/v1`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| GET | `/projects/{project_id}/structure` | 结构树（单位工程/分部等），带资料计数 | 项目成员 |
| POST | `/projects/{project_id}/structure` | 新建节点 `{name,node_type,code?,parent_id?,...}` | `editor` 且未归档 |
| PATCH | `/structure/{node_id}` | 修改节点；禁止自引用与环 | `editor` 且未归档 |
| DELETE | `/structure/{node_id}` | 删除节点；有关联资料时返回 409 | `owner` 且未归档 |
| POST | `/projects/{project_id}/structure/reorder` | 排序 `{node_ids:[...]}` | `editor` 且未归档 |

## 模板引擎 `/api/v1/templates`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| GET | `/templates` | 模板列表；支持 `search/status/category/professional_type/region/standard_version/document_type/project_type/effective_only/sort/order` 与分页 | 登录（仅 public 或本人私有） |
| GET | `/templates/meta` | 返回库内实际存在的分类、专业、地区、标准版本、资料类型、工程类型、状态 | 登录 |
| GET | `/templates/{template_id}` | 模板详情（含全部版本） | 登录 |
| POST | `/templates` | 创建模板（同时创建 v1，可 `publish`）；见下方 payload | `system_admin` |
| POST | `/templates/validate` | 离线校验模板结构，不落库 | 登录 |
| POST | `/templates/{template_id}/validate` | 以版本 payload 校验模板结构 | 登录 |
| POST | `/templates/{template_id}/versions` | 发布新版本 `{field_schema,table_layout,...,change_summary,publish}` | `system_admin` |
| POST | `/templates/{template_id}/publish?version_id=...` | 发布指定版本（其余版本转 archived） | `system_admin` |
| PATCH | `/templates/{template_id}/status` | 生命周期 `{status,reason,version_id?}`；deprecated/disabled 必须 reason | `system_admin` |
| GET | `/templates/{template_id}/versions` | 版本列表 | 登录 |

创建模板 payload（与 `templates/starter/*.json` 完全一致）：

```json
{
  "template_code": "TPL-BASE-001",
  "template_name": "工程基本信息表（示例）",
  "category": "基础信息",
  "professional_type": "通用",
  "applicable_region": "示例（不限地区）",
  "standard_reference": "示例表格，不引用具体规范条文",
  "source_note": "原创示例……",
  "description": "……",
  "document_type": "检验批",
  "project_type": "住宅",
  "standard_code": "GB 50300-2013",
  "standard_name": "建筑工程施工质量验收统一标准",
  "standard_version": "2013版",
  "standard_effective_date": "2014-06-01",
  "standard_expiry_date": null,
  "keywords": "检验批,质量验收",
  "applicable_scope": "示例范围",
  "visibility": "public",
  "formulas": {"D2": "=SUM(B2:B10)", "D3": "=ROUND(D2/3,2)"},
  "field_schema": {"fields": [{"name": "project_name", "label": "工程名称", "type": "autofill", "autoFill": "project.name", "required": true}]},
  "table_layout": {
    "rows": 10, "cols": 6, "headerRows": 1,
    "repeatHeader": true, "showPageNumbers": true, "showTotalPages": true,
    "colWidths": [40,40,40,40,40,40], "rowHeights": [12,12,12,12,12,12,12,12,12,12],
    "merges": [{"r1":0,"c1":0,"r2":0,"c2":5}],
    "styles": {"A1":{"bold":true,"align":"center","font_size":12}},
    "cellTypes": {"A3":{"type":"date"},"C3":{"type":"select","options":["合格","不合格"]}},
    "footer": "示例页脚"
  },
  "validation_rules": {
    "rules": [{"field":"deviation","expression":"deviation <= allowed_deviation","message":"提示语"}],
    "table_rules": {
      "required_cells": ["A3"],
      "cell_rules": [{"ref":"B3","type":"number","min":0,"message":"B3 必须为非负数字"}],
      "row_rules": [{"row":2,"required_cols":[0,"B"],"message":"第 3 行必填"}]
    }
  },
  "print_config": {"page_size":"A4","orientation":"portrait","margins":{"top":18,"bottom":18,"left":15,"right":15},"signature":true,"font_size":10},
  "publish": true
}
```

字段 `type` 合法值：`text`、`textarea`、`number`、`date`、`select`、`multiselect`、`checkbox`、
`dynamic_table`、`autofill`、`readonly`。`autoFill` 合法来源：`project.name`、`project.code`、
`project.build_unit`、`project.construction_unit`、`project.supervision_unit`、`project.design_unit`、
`project.survey_unit`、`project.address`、`project.project_manager`、`project.start_date`、
`project.planned_end_date`、`structure.unit_name`、`structure.part`。
结构校验要求：`fields` 非空；选择类型必须有 `options`；行列 1-500 / 1-100；`headerRows`
0 到行数；`rowHeights` 长度等于行数（毫米，3-200）；`colWidths` 长度等于列数（相对权重）；
`merges` 不得越界、重叠、单格或跨重复表头边界，单块 ≤2000 格；`cellTypes` 仅允许
`text/date/number/signature/select`，select 必须有 `options`；`page_size` 属于
`A4/A3/B5/Letter`；页边距在 0-60mm；`rules` 引用字段、`table_rules` 的 A1 坐标/行列引用
必须存在。规则表达式只支持受控的简单比较 `字段 >=|<=|>|<|== 字段`，不执行任意代码。

`formulas` 以 A1 单元格为键，支持常量、单元格/区域引用、`+ - * /`、括号与
`SUM/COUNT/MIN/MAX/AVERAGE/ROUND`；公式长度 ≤500、AST ≤200 节点、深度 ≤20、引用 ≤100、
单区域 ≤2000 格、参数 ≤20。公式结果单独返回，不覆盖原始输入。运行期错误在
`formula_errors` 中定位，完成资料与正式导出会被阻断。模板状态为
`draft/review/published/deprecated/disabled`，已发布版本不可修改。

资料级表格结构修改放在保存请求的 `data.__layout`，字段同上；旧 `data.__merges` 仍兼容。
布局非法返回 422 `INVALID_LAYOUT`，详情在 `error.details`。

## 资料目录与编制 `/api/v1`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| GET | `/projects/{project_id}/categories` | 资料目录树（含文档计数） | 项目成员 |
| POST | `/projects/{project_id}/categories` | 新建目录 `{name,parent_id?,code?,sort_order?}` | `editor` 且未归档 |
| PATCH | `/categories/{category_id}` | 修改目录 | `editor` 且未归档 |
| DELETE | `/categories/{category_id}` | 删除目录；非空或含子目录返回 409 | `editor` 且未归档 |
| GET | `/projects/{project_id}/documents` | 资料列表；`category_id`、`status`、`search`、分页 | 项目成员 |
| POST | `/projects/{project_id}/documents` | 创建资料 `{template_version_id,title,category_id?,code?,structure_node_id?}`；自动填充项目信息 | `editor` 且未归档 |
| GET | `/documents/{document_id}` | 资料详情（结构化数据、单元格、计算值、模板、项目信息） | 项目成员 |
| PATCH | `/documents/{document_id}` | 修改 `title`/`code`/`status`；每次生成新版本 | `editor` 且未归档 |
| DELETE | `/documents/{document_id}` | 删除资料；审计中保留数据快照 | `editor` 且未归档 |
| POST | `/documents/{document_id}/save` | 保存 `{version,data,cells,reason?,change_summary?,status?}`；版本不匹配返回 409 并回传服务端最新数据 | `editor` 且未归档 |
| POST | `/documents/{document_id}/validate` | 统一校验字段/单元格/行/合计/公式，返回 `rule_id/rule_type/severity/coordinate/actual_value/expected_value` | 项目成员 |
| POST | `/documents/{document_id}/migrations/preview` | 只读迁移预览 `{target_template_version_id,mapping}`：字段/布局/规则/公式差异、冲突、转换结果、`can_migrate` | 项目 `editor` |
| POST | `/documents/{document_id}/migrations` | 执行迁移 `{target_template_version_id,mapping,expected_version,reason}`；事务生成新资料版本并写迁移记录/审计 | 项目 `editor` 且未归档 |
| GET | `/documents/{document_id}/migrations` | 迁移记录列表 | 项目成员 |
| GET | `/documents/{document_id}/versions` | 资料版本列表（倒序） | 项目成员 |
| POST | `/documents/{document_id}/restore/{version_id}` | 恢复历史版本（生成新版本，不删除历史） | `editor` 且未归档 |
| POST | `/documents/{document_id}/copy` | 复制资料 `{target_project_id?,target_category_id?,title?}` | `editor` 且未归档 |
| POST | `/documents/{document_id}/move` | 移动资料 `{category_id?,structure_node_id?}` | `editor` 且未归档 |
| POST | `/documents/batch` | 批量改状态/目录 `{document_ids:[...],target_category_id?,status?}`，最多 200 条 | 各资料所在项目 `editor` |
| POST | `/documents/import/preview` | multipart 上传 `.xlsx/.xlsm` 预览（跳过公式，不执行） | 登录 |
| POST | `/documents/import/xlsx` | multipart + 表单 `project_id,template_version_id,title,rows,cols,category_id?` 确认导入 | `editor` 且未归档 |

## 导入导出与附件 `/api/v1`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| POST | `/documents/{document_id}/export/xlsx` | 生成 XLSX 导出任务，返回 `ExportOut` | 项目成员 |
| POST | `/documents/{document_id}/export/pdf` | 生成 PDF 导出任务（按 print_config 排版） | 项目成员 |
| GET | `/exports/{export_id}` | 下载导出文件；未完成返回 409 | 项目成员 |
| POST | `/documents/{document_id}/attachments` | multipart 上传附件；允许 PDF/图片/Excel/Word，默认上限 20MB | `editor` 且未归档 |
| GET | `/documents/{document_id}/attachments` | 附件列表 | 项目成员 |
| GET | `/attachments/{attachment_id}/download` | 下载附件 | 项目成员 |
| DELETE | `/attachments/{attachment_id}` | 删除附件（写审计） | 项目 `editor` |

## 审计 `/api/v1`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| GET | `/projects/{project_id}/audit-logs` | 项目操作审计日志；`action` 模糊过滤、分页 | 项目成员 |

## 典型调用顺序

1. `POST /auth/register`（首个用户为管理员）→ `POST /auth/login`；
2. `POST /templates`（或运行 `scripts/import_templates.py` 批量导入）；
3. `POST /projects` → `POST /projects/{id}/structure` → `POST /projects/{id}/categories`；
4. `GET /templates` 取得已发布模板版本 id → `POST /projects/{id}/documents`；
5. `POST /documents/{id}/validate` → `POST /documents/{id}/save` → `POST /documents/{id}/export/pdf`；
6. `GET /projects/{id}/audit-logs` 核查操作记录。

## v1.3 审核会签 `/api/v1`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| POST | `/templates/{template_id}/reviews` | 提交审核 `{version_id,reviewer_ids,mode,required_approvals,due_hours?}` | 模板作者/管理员 |
| GET | `/templates/{template_id}/reviews` | 审核历史（步骤、意见、快照 hash） | 模板可见/审核参与人 |
| GET | `/reviews/tasks?scope=pending|done` | 我的待办/已办 | 登录 |
| GET | `/reviews/{review_id}` | 审核详情 | 审核参与人/管理员 |
| POST | `/reviews/{review_id}/decision` | `{action:approve|return|reject,comment,force?}` | 当前审核人；强制自审仅管理员 |
| POST | `/reviews/{review_id}/withdraw` | 撤回 `{reason?}` | 提交人/管理员 |
| POST | `/reviews/{review_id}/cancel` | 取消审批 `{reason?}` | 管理员 |
| POST | `/reviews/expire-overdue` | 扫描并退回超时审核 | 管理员 |
| POST | `/templates/{template_id}/publish?version_id=&force=&reason=` | 发布；无批准返回 409 `REVIEW_REQUIRED` | 作者/管理员；force 仅管理员且必须原因 |

## v1.3 批量迁移 `/api/v1`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| POST | `/projects/{project_id}/migrations/assess` | 只读评估 `{target_template_version_id,document_ids?,mapping?}` | 项目 `editor` |
| POST | `/projects/{project_id}/migration-jobs` | 创建任务 `{...,idempotency_key?,auto_start?}` | 项目 `editor` |
| GET | `/projects/{project_id}/migration-jobs` | 任务列表 | 项目成员 |
| GET | `/migration-jobs/{job_id}` | 任务详情 + 逐资料结果（分页） | 项目成员 |
| POST | `/migration-jobs/{job_id}/run` | 同步执行/恢复；`background=true` 后台 | 项目 `editor` |
| POST | `/migration-jobs/{job_id}/retry` | 重置失败/冲突/取消项 | 项目 `editor` |
| POST | `/migration-jobs/{job_id}/cancel` | 取消任务 | 项目 `editor` |

## v1.3 组织、配额与存储 `/api/v1`

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| POST | `/organizations` | 创建企业 | 系统管理员 |
| GET | `/organizations` | 我所属组织 | 登录 |
| GET/POST | `/organizations/{id}/members` | 成员列表/添加或邀请 | 组织 `admin` |
| PATCH | `/organizations/{id}/members/{member_id}` | 角色/状态 | 组织 `admin` |
| POST | `/organizations/invitations/accept` | 接受邀请 `{token}` | 被邀请用户 |
| GET/PUT | `/organizations/{id}/quota` | 查看/配置配额 | 组织管理员 |
| GET | `/organizations/{id}/usage` | 用量明细 | 组织成员 |
| GET | `/organizations/{id}/usage/snapshot` | 用量汇总 | 组织成员 |
| POST | `/storage/integrity/check?project_id=` | 文件完整性巡检 | 项目 `editor`/管理员 |
| GET | `/storage/integrity/reports` | 报告列表 | 项目成员/管理员 |
| GET | `/storage/integrity/reports/{id}` | 报告详情 | 项目成员/管理员 |
| POST | `/storage/integrity/reports/{id}/delete-orphans` | 删除报告确认的孤儿 | 项目 `editor`/管理员 |
| POST | `/storage/integrity/reports/{id}/repair-missing` | 标记缺失附件 | 项目 `editor`/管理员 |

## v1.3 运维 `/`

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health/live` | Liveness |
| GET | `/health/ready` | Readiness（DB + 存储） |
| GET | `/health/deps` | 依赖健康（不泄漏配置） |
| GET | `/metrics` | Prometheus 指标；生产需 `X-Metrics-Token` |
| GET | `/api/v1/ops/alerts` | 告警评估（管理员） |
| GET | `/api/v1/ops/metrics` | 指标 JSON 快照（管理员） |
| POST | `/api/v1/ops/jobs/recover` | 接管陈旧迁移任务（管理员） |

## v1.3 行为变更与新增错误码

### 权限与隔离

- 非系统管理员的工程列表、完整性报告列表、用户目录均按「项目成员 + 活跃组织」双重过滤；被移出/组织被禁用的用户不再可见。
- 项目角色映射能力：`viewer→read`、`reviewer→review`、`editor→edit`、`owner→manage`；能力被撤销即返回 403 `INSUFFICIENT_PERMISSION`。
- 归档工程写操作统一返回 409 `PROJECT_ARCHIVED`（由 `check_project_writable` 抛出）；`system_admin` 仍可管理。
- 私有模板不可见者创建设计/资料、批量迁移评估/创建返回 404 `TEMPLATE_VERSION_UNAVAILABLE` / `TARGET_VERSION_UNAVAILABLE`。
- 导出下载需要 `export` 能力；资料复制同时校验目标工程 `editor`、目标目录归属与组织文档配额。
- 组织角色不得越级：非系统管理员只能授予/修改为不高于自身组织角色的成员角色，否则 403 `ORG_ROLE_ESCALATION`。
- 邀请仅 `status=invited` 且未过期可接受；暂停/移除会清空邀请凭据，旧 token 返回 404。

### 审核与发布

- 审核状态转换受白名单约束，非法转换返回 409 `INVALID_REVIEW_TRANSITION`；终态不可再操作。
- 并发审批/发布冲突返回 409 `REVIEW_CONFLICT`；同一模板活动审核唯一，重复提交返回 409。
- 提交审核的版本必须是当前最新版本，否则 409 `VERSION_NOT_LATEST`。
- 发布需审核 `approved`、版本绑定一致、`approved_content_hash` 与当前版本内容 hash 一致；否则 409 `REVIEW_REQUIRED` / `REVIEW_CONTENT_CHANGED`。
- 内容 hash 不包含发布期派生的 `metadata_snapshot`，发布→废止→再发布不再误报内容变更。
- 并行会签达到 `required_approvals` 后，其余待审步骤标记 `skipped`。

### 迁移任务

- 创建任务需要工程 `editor` 且工程未归档；目标模板版本必须已发布且对调用者可见。
- 幂等键相同但目标模板版本不同返回 409 `IDEMPOTENCY_KEY_CONFLICT`。
- 取消优先于完成：即使最后一项已完成，任务最终状态仍为 `cancelled`。
- 重试不会因单个耗尽尝试的失败项中止整单；无可重试项时返回 409 `RETRY_EXHAUSTED`。
- `POST /ops/jobs/recover` 仅返回实际成功重新入队的任务 ID（原子条件更新）。

### 存储与健康检查

- 对象不存在返回 404 `ATTACHMENT_NOT_FOUND`；存储凭据/网络错误返回 503 `STORAGE_UNAVAILABLE`，不再伪装为 404。
- 附件状态 `missing/corrupt/mismatch` 时下载被拒绝（404/409），不会返回损坏内容。
- 巡检在存储不可用时报告 `failed`，不会把全部附件误标 `missing`；`repair-missing` 会回正已恢复对象。
- `GET /health/live` 仅表示进程存活；`GET /health/ready` 检查 DB + 存储；`GET /health/deps` 检查 DB/存储/任务积压与僵尸任务，任一异常返回 **503**。
- `/metrics` 单进程最多 2000 条序列，超限聚合 `__overflow__`；标签值转义；未匹配路由聚合为 `<unmatched>`。

## v1.4 工程工作台与产品能力

### 工作台与目录

| 方法 | 路径 | 说明 | 权限 |
| --- | --- | --- | --- |
| GET | `/projects/{id}/workbench` | 真实状态统计、完成率、分类统计、成员、待办、最近操作、质量汇总、目录引用 | 项目成员 |
| GET | `/projects/{id}/template-usage` | 项目资料按模板/版本引用计数 | 项目成员 |
| GET | `/catalogs` | 资料目录模板（每个 code 最新版） | 登录 |
| POST | `/catalogs` | 创建目录模板草稿 | system_admin |
| POST | `/catalogs/{id}/versions` | 新建目录版本 | system_admin |
| POST | `/catalogs/{id}/publish` | 发布目录版本（同 code 旧发布版归档） | system_admin |
| GET | `/projects/{id}/catalog` | 项目当前目录配置快照 | 项目成员 |
| POST | `/projects/{id}/catalog/apply` | `{catalog_code, version?, mode: preview\|merge}` 应用目录；只新增/更新，不删除历史 | owner/editor |

### 质量检查

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/projects/{id}/quality/check` | `{document_ids?, category_id?}`；单文档免费，批量/项目级需 `quality_advanced` |
| GET | `/projects/{id}/quality/runs` | 检查历史 |
| GET | `/projects/{id}/quality/runs/{run_id}` | 单次检查结果与问题 |
| GET | `/projects/{id}/quality/issues?status=` | 质量问题列表 |
| POST | `/projects/{id}/quality/issues/{issue_id}/resolve` | 标记问题已处理 |
| GET | `/projects/{id}/quality/summary` | 未处理问题按严重度汇总（`open`） |

规则版本 `1.4.0`；检查结果仅作编辑提示，不构成合规或法律结论。

### 批量编制与批量导出

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/projects/{id}/generation-jobs` | `{template_version_id, count<=200, title_prefix?, title_start?, category_id?, common_data?, copy_from_document_id?, idempotency_key}` |
| GET | `/projects/{id}/generation-jobs` | 任务列表 |
| GET | `/projects/{id}/generation-jobs/{job_id}` | 任务与明细（失败原因） |
| POST | `/projects/{id}/generation-jobs/{job_id}/retry` | 仅重试失败明细；无失败返回 422 `NOTHING_TO_RETRY` |
| POST | `/projects/{id}/export-batches` | `{format: pdf\|xlsx, document_ids?, category_id?, status?}`，最多 500 份 |
| GET | `/projects/{id}/export-batches` | 导出任务列表 |
| GET | `/projects/{id}/export-batches/{batch_id}` | 任务详情与 manifest |
| GET | `/projects/{id}/export-batches/{batch_id}/download` | 下载 ZIP（需 export 权限） |

### 套餐权益与运营

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/billing/plans` | 套餐列表（默认 free/pro/team/enterprise，可配置） |
| POST/PATCH | `/billing/plans`、`/billing/plans/{code}` | 套餐配置（system_admin） |
| GET | `/billing/subscription?organization_id=` | 当前订阅；个人或组织维度 |
| POST | `/billing/subscribe` | 变更套餐；不接真实支付 |
| POST | `/billing/trial` | 开始试用（每账套一次） |
| POST | `/billing/cancel` | 取消订阅；已有数据保留 |
| GET | `/billing/entitlements` | 生效权益、限额与用量 |
| GET | `/billing/usage` | 当前用量 |
| GET | `/billing/events` | 订阅/试用变更记录 |
| GET | `/onboarding`、POST `/onboarding/steps` | 六步新手引导（基于真实数据） |
| GET | `/admin/analytics` | 运营统计（system_admin，含统计口径） |

### AI 辅助（可插拔预留）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/projects/{id}/documents/{document_id}/ai-suggestions` | 生成字段建议（`local-rules`，需 `ai_suggestions` 权益） |
| GET | `/projects/{id}/documents/{document_id}/ai-suggestions` | 建议列表与状态 |
| POST | `/projects/{id}/ai-suggestions/{suggestion_id}/accept` | 人工采纳并写入资料（乐观锁） |
| POST | `/projects/{id}/ai-suggestions/{suggestion_id}/reject` | 拒绝建议 |

AI 输出始终为 `pending` 建议，未经人工采纳不会写入正式资料。
