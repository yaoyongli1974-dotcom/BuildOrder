# 筑序 API 清单（v1.0）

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
| GET | `/templates` | 模板列表；`search`、`status`、分页 | 登录 |
| GET | `/templates/{template_id}` | 模板详情（含全部版本） | 登录 |
| POST | `/templates` | 创建模板（同时创建 v1，可 `publish`）；见下方 payload | `system_admin` |
| POST | `/templates/validate` | 离线校验模板结构，不落库 | 登录 |
| POST | `/templates/{template_id}/validate` | 以版本 payload 校验模板结构 | 登录 |
| POST | `/templates/{template_id}/versions` | 发布新版本 `{field_schema,table_layout,...,change_summary,publish}` | `system_admin` |
| POST | `/templates/{template_id}/publish?version_id=...` | 发布指定版本（其余版本转 archived） | `system_admin` |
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
| POST | `/documents/{document_id}/validate` | 校验必填、数值范围、日期格式、选项、正则与业务规则 | 项目成员 |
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
