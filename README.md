# 筑序 · 建筑资料云（v1.6.0）

[![CI](https://github.com/yaoyongli1974-dotcom/BuildOrder/actions/workflows/ci.yml/badge.svg)](https://github.com/yaoyongli1974-dotcom/BuildOrder/actions/workflows/ci.yml)

跨平台 B/S 建筑工程资料编制平台。以「项目 → 工程结构 → 资料目录 → 模板 → 资料」为主线，
提供模板驱动的表格编制、自动填充、版本与审计、Excel 导入、XLSX/PDF 导出与附件管理。
v1.3 在 v1.2 标准模板治理之上增加大表格虚拟化与真实浏览器性能基线、公式依赖图/增量计算、
模板审核会签、跨模板批量迁移任务、企业组织与工程隔离、文件完整性巡检、备份恢复演练与
生产可观测性门禁；不重复 v1.2 已有模板治理、公式解析、规则引擎与单资料迁移能力。

v1.2 在专业表格引擎之上增加标准模板治理（分类/专业/地区/标准版本/生命周期/私有可见性）、
受控公式与规则引擎、模板版本升级迁移（差异预览/字段映射/事务回滚/审计），
并完成路由级拆包、前端 lint 门禁与真实资料输出回归。
后端基于 FastAPI + SQLAlchemy 2.x + Alembic，默认 SQLite，生产可切换 PostgreSQL。

## 架构

```
浏览器 / SPA（frontend，Vite + React + TS）
        │  /api/v1 （nginx 反向代理）
        ▼
FastAPI 后端（backend/app）
   ├── api      路由与权限
   ├── schemas  Pydantic 请求/响应
   ├── services 业务：模板治理、公式/规则引擎、资料版本、迁移、导出、存储
   ├── core     配置、数据库、错误、审计、中间件
   └── models   SQLAlchemy 模型
        │
        ├── SQLite（开发默认） / PostgreSQL 16（生产）
        └── 上传文件目录（uploads/）
```

- 模板是纯 JSON：字段定义 + 表格版式 + 校验规则 + 打印配置，可离线校验、经 API 导入；
- 资料绑定模板的**已发布版本**，保存采用乐观锁，历史版本可恢复；
- 表格布局分两层：模板版式不可变，资料级结构修改存于 `data.__layout`，导出与编辑共用同一解析器；
- 行高单位为毫米，列宽为相对权重；单资料上限 500 行 × 100 列、单合并块 2000 格；
- 公式由专用 Lexer/Parser/AST + Decimal 计算，禁止 eval/exec；支持 SUM/COUNT/MIN/MAX/AVERAGE/ROUND；
- 模板状态为 draft → review/published → deprecated/disabled，已发布版本不可修改，变更生成新版本；
- 历史资料默认绑定原模板版本；迁移先生成只读预览，执行时在单个事务内生成新资料版本；
- 所有写操作写入审计日志；模板规则表达式受控解析，不执行任意代码。

## 快速启动（本地开发）

```bash
# 1. 后端
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 2. 前端
cd frontend
npm install && npm run dev

# 3. 导入原创示例模板（用首个注册的管理员账号）
python3 scripts/import_templates.py --base-url http://127.0.0.1:8000 \
    --username <管理员用户名> --password <密码>
```

后端文档：`http://127.0.0.1:8000/docs`；健康检查：`http://127.0.0.1:8000/health`。

## 快速启动（Docker Compose）

```bash
cp deployment/.env.example .env      # 修改 POSTGRES_PASSWORD / SECRET_KEY / CORS_ORIGINS
docker compose -f deployment/docker-compose.yml --env-file .env up -d --build
```

- 页面：`http://127.0.0.1:8080`；API：`http://127.0.0.1:8000/docs`
- 编排包含 `postgres:16-alpine`、可选 `redis`（`--profile tools`）、backend（非 root、
  自动执行 Alembic 迁移）、frontend（Node 构建 + nginx 静态与 `/api` 反代）。
- 详见 `docs/deployment.md`。

## 默认账号说明

系统**没有硬编码默认账号或默认密码**。开发环境的第一个注册用户自动成为 `system_admin`；
生产环境（`ENVIRONMENT=production`）必须配置 `BOOTSTRAP_ADMIN_TOKEN`，首次注册时携带
`X-Bootstrap-Token`，否则返回 503/403。创建首个管理员后应立即从环境删除该令牌。
之后注册的用户为普通 `user`，需由项目负责人加入项目才能参与。请妥善保管管理员凭据，
并通过 `/api/v1/auth/refresh` 轮换令牌。

## 目录结构

```
.
├── backend/                  # FastAPI 应用、迁移、E2E 测试
│   ├── app/                  # api / schemas / services / core / models
│   ├── alembic/              # 数据库迁移
│   └── tests/                # 真实业务闭环测试
├── frontend/                 # SPA 工程（Vite + React + TS）
├── templates/
│   ├── schemas/              # 模板 JSON Schema（Draft 2020-12）
│   └── starter/              # 15 张原创示例模板 JSON
├── scripts/
│   ├── validate_templates.py # 离线模板校验
│   ├── import_templates.py   # 通过真实 API 导入模板
│   ├── backup.sh / restore.sh# 数据库 + 上传目录备份恢复
│   └── _env.py               # 备份恢复共用环境变量解析
├── deployment/
│   ├── Dockerfile            # 后端镜像（Python 3.13-slim）
│   ├── frontend/Dockerfile   # 前端构建 + nginx
│   ├── docker-compose.yml    # 生产编排
│   ├── nginx/nginx.conf      # 反向代理与静态缓存
│   ├── init/                 # 初始化说明
│   └── .env.example          # 生产环境变量示例
├── docs/                     # 部署/开发/API/用户/测试文档
├── .github/workflows/ci.yml  # CI：后端测试 + 模板校验 + 前端检查
└── .dockerignore
```

## 验收清单

- [x] 后端 SQLite 全量 `pytest`：34 passed / 2 skipped（跳过仅 PostgreSQL 的并发锁用例）
- [x] 后端 PostgreSQL 16 全量 `pytest`：36 passed；迁移 upgrade/check/downgrade/upgrade 通过
- [x] 模板治理：元数据筛选、私有模板隔离、生命周期状态机、发布版本冻结、历史资料继续可编辑导出
- [x] 公式引擎：Decimal 精度、依赖/循环检测、资源上限、除零/类型/溢出错误定位，恶意表达式拒绝
- [x] 规则引擎：字段/单元格/行/合计规则，error/warning 分级，保存完成/导出阻断与坐标定位
- [x] 模板迁移：差异预览只读、字段映射/类型转换、并发乐观锁、失败回滚、迁移记录与审计、历史版本保留
- [x] `python3 scripts/validate_templates.py` 15/15 通过（149 个字段，Schema 严格校验）
- [x] 模板导入首次全部成功，重复执行全部跳过；15 张模板逐张创建资料可用
- [x] 资料校验、乐观锁冲突（409）、版本恢复、XLSX/PDF 导出、附件与审计闭环
- [x] v1.1 表格引擎：行列增删/移动、合并拆分、行高列宽、单元格类型、撤销重做
- [x] PDF/XLSX 多页、重复表头、页码/总页数、合并、长文本换行、字段与动态行
- [x] 前端 lint（0 error）/ typecheck / 14 文件 75 用例 / production build 全部通过
- [x] 前端路由级懒加载：首屏 JS gzip 约 233 KB（v1.1 单包约 469 KB，下降约 50%）
- [x] 真实服务联调：公式结果与 PDF/XLSX 一致；模板升级后历史版本仍绑定原模板并保留原数据
- [x] 真实浏览器联调：注册/登录/建项目/结构/目录/建资料/编辑保存/刷新恢复/预览
- [x] 备份文件非空且含 SHA-256 清单；恢复前自动生成保护性备份，实测可恢复
- [x] Docker Compose 真实构建、启动、健康检查、代理、非 root、重启持久化（CI）
- [x] GitHub Actions 8 个 job 全绿，`release-gate` 汇总门禁

## 合规声明

`templates/starter/` 中的模板均为**本项目原创示例**，不是对任何商业模板库或法定表格的复制，
也不覆盖任何地区的法定工程资料体系。所有示例默认值与选项均以「示例」开头，不预置验收结论、
不替代法定签字盖章和验收程序。实际使用前，请依据项目所在地现行规范、合同约定及参建各方
要求核定表格内容、审批流程与签署责任。

## 文档索引

- [部署与运维](docs/deployment.md)
- [开发指南](docs/development.md)
- [API 清单](docs/api.md)
- [用户使用指南](docs/user-guide.md)
- [测试与验收](docs/testing.md)
- [v1.0.1 生产可靠性验证报告](docs/v1.0.1-verification.md)
- [v1.1 专业表格引擎技术报告](docs/v1.1-table-engine.md)
- [v1.3 交付报告](docs/v1.3-delivery-report.md)
- [v1.3 大表格性能报告](docs/v1.3-performance-report.md)
- [v1.3 公式增量计算报告](docs/v1.3-formula-incremental-report.md)
- [v1.3 模板审核工作流](docs/v1.3-review-workflow.md)
- [v1.3 迁移任务可靠性](docs/v1.3-migration-jobs.md)
- [v1.3 权限、存储与安全](docs/v1.3-security-storage.md)
- [v1.3 生产运维与验收](docs/v1.3-operations.md)
- [v1.2 标准模板治理、公式规则与迁移报告](docs/v1.2-governance-report.md)
