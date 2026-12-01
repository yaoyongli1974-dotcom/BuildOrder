# 筑序 · 建筑资料云（v1.0 MVP）

[![CI](https://github.com/yaoyongli1974-dotcom/BuildOrder/actions/workflows/ci.yml/badge.svg)](https://github.com/yaoyongli1974-dotcom/BuildOrder/actions/workflows/ci.yml)

跨平台 B/S 建筑工程资料编制平台。以「项目 → 工程结构 → 资料目录 → 模板 → 资料」为主线，
提供模板驱动的表格编制、自动填充、版本与审计、Excel 导入、XLSX/PDF 导出与附件管理。
后端基于 FastAPI + SQLAlchemy 2.x + Alembic，默认 SQLite，生产可切换 PostgreSQL。

## 架构

```
浏览器 / SPA（frontend，Vite + React + TS）
        │  /api/v1 （nginx 反向代理）
        ▼
FastAPI 后端（backend/app）
   ├── api      路由与权限
   ├── schemas  Pydantic 请求/响应
   ├── services 业务：模板校验、资料版本、自动填充、导出、存储
   ├── core     配置、数据库、错误、审计、中间件
   └── models   SQLAlchemy 模型
        │
        ├── SQLite（开发默认） / PostgreSQL 16（生产）
        └── 上传文件目录（uploads/）
```

- 模板是纯 JSON：字段定义 + 表格版式 + 校验规则 + 打印配置，可离线校验、经 API 导入；
- 资料绑定模板的**已发布版本**，保存采用乐观锁，历史版本可恢复；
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

系统**没有硬编码默认账号或默认密码**。首次部署后通过 `POST /api/v1/auth/register`
注册的第一个用户自动成为 `system_admin`；之后注册的用户为普通 `user`，需由项目负责人
加入项目才能参与。请妥善保管首个管理员凭据，并通过 `/api/v1/auth/refresh` 轮换令牌。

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

- [x] 后端 `pytest -q` 全部通过（真实 API、真实数据库、真实文件与 PDF；7 项）
- [x] `python3 scripts/validate_templates.py` 15/15 通过（149 个字段）
- [x] 模板导入首次全部成功，重复执行全部跳过
- [x] 用模板创建资料，autofill 字段正确带入项目与结构信息
- [x] 资料校验、乐观锁冲突、版本恢复、XLSX/PDF 导出、附件与审计闭环
- [x] 真实浏览器联调：注册/登录/建项目/结构/目录/建资料/编辑保存/刷新恢复/预览
- [x] 备份文件非空且含 SHA-256 清单；恢复前自动生成保护性备份，实测可恢复
- [ ] `docker compose` 启动验证（当前开发环境未安装 Docker，配置与镜像文件已提供）
- [ ] GitHub Actions 实跑（本地等价命令：后端 pytest、模板校验、前端 typecheck/test/build 均通过）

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
