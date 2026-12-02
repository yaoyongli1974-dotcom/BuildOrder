# 开发指南

## 环境要求

- Python 3.13（后端，FastAPI + SQLAlchemy 2.x + Alembic）
- Node.js 20+（前端，Vite + React + TypeScript）
- SQLite（默认）或 PostgreSQL 16（生产可选）

## 本地后端

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 开发模式：启动时 init_db() 幂等建表
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

访问 `http://127.0.0.1:8000/docs` 查看接口文档，`/health` 做健康检查。

切换 PostgreSQL（先创建空库）：

```bash
export DATABASE_URL='postgresql+psycopg://zhuxu:密码@127.0.0.1:5432/zhuxu'
cd backend && alembic upgrade head
```

## 本地前端

前端源码目录为 `frontend/src`、`frontend/tests`。在 `frontend/` 下执行：

```bash
npm install
npm run dev          # 开发服务器，VITE_API_BASE_URL 指向 /api/v1
npm run typecheck
npm run test
npm run build        # 产物 frontend/dist
```

开发环境中 nginx 未启用，Vite 开发服务器已把 `/api` 代理到 `http://127.0.0.1:8000`
（见 `frontend/vite.config.ts`）。前端源码与 14 个测试文件（75 用例）均在仓库内，CI 会执行
lint、typecheck、test 与 build（见 `docs/testing.md`）。

## 数据库迁移

- 模型：`backend/app/models/**`；Pydantic 模型：`backend/app/schemas/**`。
- 迁移脚本：`backend/alembic/versions/`。新增模型字段后：

  ```bash
  cd backend
  alembic revision --autogenerate -m "变更说明"
  alembic upgrade head
  ```

- 生产不要用 `init_db()` 建表，始终 `alembic upgrade head`。

## 代码分层

| 目录 | 职责 |
| --- | --- |
| `backend/app/api/` | 路由：认证、项目、结构、模板、资料、导出、附件、审计 |
| `backend/app/schemas/` | 请求/响应 Pydantic 模型 |
| `backend/app/services/` | 业务：模板治理、公式/规则引擎、资料版本、版本迁移、自动填充、表格布局、存储、Excel/PDF 导出 |
| `frontend/src/utils/tableOps.ts` | 前端表格结构纯函数：行列/合并/校验，与后端布局语义对齐 |
| `backend/app/core/` | 配置、数据库会话、依赖、错误、审计、中间件、安全 |
| `backend/tests/` | E2E、公式安全、治理/规则/迁移、PostgreSQL 并发测试 |
| `templates/starter/` | 原创示例模板 JSON（导入数据源） |
| `templates/schemas/` | 模板 JSON Schema（Draft 2020-12） |
| `scripts/` | 模板校验/导入、备份/恢复 |

## 模板开发约定

1. 复制 `templates/starter/` 中任一 JSON，修改 `template_code` 等元数据；
2. `source_note` 必须写明原创示例、适用地区、专业、版本与示例数据标注；
3. 所有示例默认值/选项以「示例」开头，不写验收结论；
4. 字段 `name` 使用英文蛇形命名，`type` 取值见 `docs/api.md`；
5. 运行 `python3 scripts/validate_templates.py` 校验后再导入；
6. 导入：`python3 scripts/import_templates.py --base-url http://127.0.0.1:8000 --username <管理员> --password <密码>`。

## 错误处理与审计

- 业务异常统一用 `app.core.errors.err(status, code, message, details)`；
- 所有写操作通过 `record_audit` 记录操作者、项目、摘要与 request_id；
- 资料保存带乐观锁：版本不匹配返回 409 和服务器最新数据，前端必须重新加载，不得静默覆盖。

## 表格布局约定

- 模板基础布局在 `template_versions.table_layout`，资料级修改在 `document_data.data.__layout`；
- 保存、模板发布、PDF/XLSX 导出统一调用 `table_layout_service.resolve_and_validate`，
  不允许各入口自行解析布局；
- `rowHeights` 是毫米，`colWidths` 是相对权重；前端转百分比、后端按总宽归一化；
- 合并区域不得越界、重叠、跨重复表头边界，单块 ≤2000 格；行列上限 500×100；
- 旧资料仅有 `data.__merges` 时必须继续可读：与模板合并冲突的旧项跳过，不拒绝保存；
- 修改布局语义时，必须同时更新后端校验、`tableOps.ts`、PDF/XLSX 导出和回归测试。

## 模板治理与公式约定

1. 已发布模板版本不可修改；字段/规则/公式调整必须 `POST /templates/{id}/versions` 创建新版本；
2. 发布前必须通过 Schema、布局、规则、公式校验；发布时冻结 `metadata_snapshot`；
3. 模板可见性只有 `public/private`；非管理员看不到他人私有模板；
4. `deprecated/disabled` 必须填写状态原因；停用后禁止新建资料，历史资料仍可编辑导出；
5. 公式只存表达式字符串，由 `formula_service` 的 Lexer/Parser/AST 解析，禁止 `eval/exec`；
6. 公式结果存 `formula_results`，原始输入 `cells` 不被覆盖；PDF/XLSX 用 `effective_cells`；
7. 新增函数必须加入白名单、参数校验、单元测试和安全测试，不得直接调用 Python 内置函数；
8. 规则问题统一由 `rule_service.validate_document_data` 生成，禁止在 API/前端另建校验逻辑。

## 历史资料迁移约定

- 资料默认绑定原模板版本，模板升级不会自动改历史资料；
- 预览接口只读，不写 `document_migrations` 或资料表；
- 执行迁移必须锁定资料、校验 `expected_version`、重新分析、单事务提交；
- 迁移生成新的 `document_versions`，旧版本快照不可修改；
- 字段转换失败、目标必填缺失、非空未映射字段、目标规则/公式失败都必须阻止迁移；
- 迁移记录含来源/目标模板版本、来源/目标数据版本、映射、校验结果、操作者与时间。

## 安全提示

- 生产必须设置长随机 `SECRET_KEY`（`.env`），否则应用以 production 模式启动会直接报错；
- 上传文件限制 20MB，Excel 导入限制 5000 行/200 列并校验压缩包安全性；
- 规则表达式只支持受控比较，不执行任意 Python 代码；公式由专用解析器执行；
- 公式上限：长度 500、AST 200 节点、深度 20、引用 100、单区域 2000 格、参数 20；
- 前端 lint 使用 ESLint 9 + TypeScript + React Hooks，CI 中 `--max-warnings 50`。
