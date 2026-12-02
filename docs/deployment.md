# 部署与运维

## 一、本地开发部署

1. 复制 `.env.example` 为 `.env`，按需修改（开发默认 SQLite）。
2. 启动后端：`cd backend && uvicorn app.main:app --reload --port 8000`。
3. 启动前端：`cd frontend && npm install && npm run dev`。
4. 注册首个用户（自动成为系统管理员），再导入模板：

   ```bash
   python3 scripts/import_templates.py --base-url http://127.0.0.1:8000 \
       --username admin --password '你的密码'
   ```

## 二、Docker Compose 生产部署

1. 准备环境变量：

   ```bash
   cp deployment/.env.example .env
   # 必须修改：POSTGRES_PASSWORD、SECRET_KEY、CORS_ORIGINS、BOOTSTRAP_ADMIN_TOKEN
   ```

2. 构建并启动（在仓库根目录执行）：

   ```bash
   docker compose -f deployment/docker-compose.yml --env-file .env up -d --build
   ```

3. 服务说明：

   | 服务 | 镜像/构建 | 端口 | 说明 |
   | --- | --- | --- | --- |
   | `db` | `postgres:16-alpine` | `127.0.0.1:5432` | 数据卷 `pgdata` 持久化；健康检查 `pg_isready` |
   | `backend` | `deployment/Dockerfile`（Python 3.13-slim） | `8000` | 非 root 运行；启动先 `alembic upgrade head`；上传/备份/日志使用命名卷 |
   | `frontend` | `deployment/frontend/Dockerfile`（Node 构建 + nginx-unprivileged） | `8080` | 非 root（uid 101）运行，容器内监听 8080；静态 SPA + `/api` 反代 |
   | `redis` | `redis:7-alpine` | 不暴露 | 可选，`--profile tools` 时启用 |

4. 访问：`http://服务器IP:8080`，API 文档 `http://服务器IP:8000/docs`。
5. 初始化首个管理员（生产必须带初始化令牌，防止公网抢占）：

   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
     -H 'Content-Type: application/json' \
     -H "X-Bootstrap-Token: $BOOTSTRAP_ADMIN_TOKEN" \
     -d '{"username":"admin","email":"admin@example.com","password":"替换为强密码","full_name":"系统管理员"}'
   ```

   首个用户建立后令牌不再生效；建议随后从 `.env` 删除 `BOOTSTRAP_ADMIN_TOKEN` 并重启 backend。
   未配置该令牌时，生产环境会拒绝首个用户注册（503 `BOOTSTRAP_DISABLED`）。
6. 导入模板（在宿主机执行，`--base-url` 指向 `http://127.0.0.1:8000`）。
7. 常用命令：

   ```bash
   docker compose -f deployment/docker-compose.yml ps
   docker compose -f deployment/docker-compose.yml logs -f backend
   docker compose -f deployment/docker-compose.yml exec backend alembic current
   docker compose -f deployment/docker-compose.yml down          # 保留数据卷
   ```

> 前端镜像使用仓库内的 `frontend/src`、`frontend/tests` 与 `package-lock.json` 构建；
> 构建阶段执行 `npm ci && npm run build`，产物由 nginx 提供。

## 二·1 多 Worker 与连接池（v1.5.3）

- `WEB_CONCURRENCY` 控制 uvicorn worker 数；默认 compose 为 2，生产按 CPU 与数据库容量调整。
- 每个 worker 独立连接池；总连接数近似：

  ```text
  WEB_CONCURRENCY × (DB_POOL_SIZE + DB_MAX_OVERFLOW)
  ```

  必须小于 PostgreSQL `max_connections`，并为备份、迁移、运维预留至少 20%。
- 默认 `DB_POOL_SIZE=5`、`DB_MAX_OVERFLOW=5`；8 worker 约 80 连接。不要用无限增加 worker
  掩盖数据库瓶颈：先用 `pg_stat_activity`、`pg_locks`、P95/P99 和连接池等待定位。
- `RATE_LIMIT_PER_MINUTE` 当前是**进程内**限流，多 worker 下总有效阈值约为 N 倍；
  公网生产建议在 nginx/网关做全局限流，或后续接入 Redis。
- `/metrics` 也是进程内指标；多 worker 需由 Prometheus 分别抓取每个 worker，或接入聚合层。
- 会话、刷新令牌、迁移/导出任务状态均在 PostgreSQL 中，多 worker 不依赖粘性会话；
  任务使用条件 UPDATE 认领，避免重复执行。
- 备份脚本使用文件锁；多 worker 不改变备份互斥，但备份与恢复仍应在维护窗口停止写入。

### 滚动升级与回滚（需在生产主机执行）

1. 镜像使用 commit SHA 不可变 tag，记录当前 tag、`alembic current`、最近成功备份。
2. 新版本先启动一个 worker/副本并通过 `/health/ready`，再逐步替换；数据库迁移必须向后兼容。
3. 回滚时停止写入 → 切回上一镜像 tag → 必要时 `alembic downgrade`（仅对可逆迁移）→
   验证登录、资料读取、附件下载、订单只读查询。
4. 保存 `docker compose ps`、镜像 tag、迁移版本、健康检查、回滚耗时与错误日志。

## 三、反向代理说明

`deployment/nginx/nginx.conf`：

- `/api/` 原样转发到 `backend:8000`（保留 `/api` 前缀），带超时与真实 IP 头；
- `/healthz` 本地返回 200，供容器健康检查；
- `/assets/` 带内容哈希资源缓存 1 年并标记 immutable；
- 其余路径 `try_files ... /index.html`，支持 SPA 路由；
- 开启 gzip，上传上限 25MB（略高于后端 20MB 限制）。

公网部署时，建议在 nginx 前再加 TLS 终止层（或改为 HTTPS server 段），并把
`CORS_ORIGINS` 收紧为实际域名。

## 四、备份与恢复

备份脚本按 `.env` 的 `DATABASE_URL` 自动识别 SQLite / PostgreSQL，备份到 `backups/<时间戳>_<模式>/`，
包含数据库快照、`uploads.tar.gz` 与带 SHA-256 的 `manifest.txt`。

```bash
# SQLite（默认，宿主机执行）
bash scripts/backup.sh

# PostgreSQL（.env 指向 127.0.0.1:5432）
# 必须使用与服务器同主版本的 pg_dump/pg_restore（PostgreSQL 16）
bash scripts/backup.sh

# 恢复：交互确认
bash scripts/restore.sh backups/20261201_120000_sqlite

# 非交互（务必先停止后端）
FORCE=1 bash scripts/restore.sh --latest
```

恢复脚本会：

1. 校验备份目录、数据库文件存在且非空，模式与当前 `DATABASE_URL` 一致；
2. 按 `manifest.txt` 校验数据库与上传归档的 SHA-256，拒绝截断/篡改的备份；
3. 打印覆盖警告，需要输入 `yes` 确认（`FORCE=1` 跳过）；
4. 恢复前自动再备份当前数据（带 `_pre-restore` 标签，不与恢复源同名）；
5. SQLite 用原子替换恢复并清理 WAL/SHM；PostgreSQL 用 `pg_restore --clean --if-exists`；
6. 校验存在非空 `uploads.tar.gz` 时才恢复上传目录，否则只恢复数据库并明确警告。

备份脚本自身保护：`flock` 防并发、临时目录写完后原子重命名、磁盘空间预检（`MIN_FREE_BYTES` 可调）。
PostgreSQL 的 `pg_dump` 必须与服务器主版本一致，否则可能出现 `transaction_timeout` 或归档版本不兼容。

生产建议：停止后端或进入维护窗口后再恢复；把 `backups/` 同步到异地存储。

## 五、升级与回滚

1. 升级：备份 → 拉取代码 → `docker compose ... up -d --build`（迁移自动执行）→ 检查 `/health`。
2. 回滚：切回旧镜像 → 如需数据回滚，按上文执行 `restore.sh`。
3. 模板变更：新增/修改 `templates/starter/*.json` → `validate_templates.py` → 由管理员导入；
   已存在编码会跳过，需要更新请使用模板版本 API（`POST /templates/{id}/versions`）。

## v1.3 → v1.4 升级说明

### 1. 升级前检查

1. 确认当前版本与迁移版本：`alembic current` 应为 `f7a8b9c0d1e2`。
2. 完成数据库与附件备份，并在隔离库演练恢复。
3. 确认 `.env` 中 `SECRET_KEY`、`CORS_ORIGINS`、`POSTGRES_PASSWORD` 已配置，生产不得使用 SQLite 或 `CORS_ORIGINS=*`。
4. 预留维护窗口：迁移只新增表/列与索引，不删除既有数据。

### 2. 执行升级

```bash
git fetch --all
git checkout <v1.4 commit>
docker compose -f deployment/docker-compose.yml --env-file .env build
docker compose -f deployment/docker-compose.yml --env-file .env run --rm backend alembic upgrade head
docker compose -f deployment/docker-compose.yml --env-file .env up -d
```

后端容器启动命令本身也执行 `alembic upgrade head`，手工执行一次可用于提前暴露迁移问题。

### 3. v1.4 迁移内容

迁移 `b8c9d0e1f2a3`（`down_revision=f7a8b9c0d1e2`）：

- `templates` 新增 `tags`、`stages`、`document_category`、`usage_notes`。
- `export_jobs` 新增 `batch_id` 与索引。
- 新增 `plans`、`subscriptions`、`subscription_events`。
- 新增 `catalog_templates`、`project_catalogs`。
- 新增 `quality_runs`、`quality_issues`。
- 新增 `generation_jobs`、`generation_job_items`。
- 新增 `export_batches`。
- 新增 `onboarding_states`、`ai_suggestions`。

迁移兼容 SQLite 与 PostgreSQL 16；新列均有默认值，可在线执行。

### 4. 套餐初始化

首次调用 `GET /api/v1/billing/plans` 或 `GET /billing/entitlements` 时自动写入默认套餐：

| 编码 | 名称 | 项目 | 成员 | 资料 | 存储 |
| --- | --- | --- | --- | --- | --- |
| free | 免费体验版 | 20 | 10 | 1000 | 200MB |
| pro | 个人专业版 | 50 | 10 | 5000 | 5GB |
| team | 团队版 | 200 | 50 | 50000 | 50GB |
| enterprise | 企业版 | 不限 | 不限 | 不限 | 不限 |

可在“套餐权益”或管理接口调整，不要在前端硬编码。

### 5. 升级后验证

```bash
curl -fsS https://<域名>/health/ready
curl -fsS https://<域名>/api/v1/billing/plans
```

- 登录后检查工程工作台统计、目录应用、质量检查、批量编制/导出。
- 验证既有资料可打开、保存、导出，历史模板版本未变化。
- 检查审计日志出现 `catalog.apply`、`quality.check`、`generation.*`、`export.batch.*`、`billing.*` 等新动作。

### 6. 回滚

代码回滚到 v1.3 前，先确认是否需要 `alembic downgrade f7a8b9c0d1e2`。该 downgrade 会删除 v1.4 新增表/列，**必须先备份**；已有资料、模板、附件不受影响。

### 7. 运行要求

- 后台任务（批量编制、批量导出）由 API 进程的 `BackgroundTasks` 执行；多实例部署时需避免同一任务被重复触发，当前通过条件更新抢占与幂等键保证单次执行。
- 生产建议至少 2 个 worker 并由反向代理限制请求体（默认 nginx `client_max_body_size 25m`）。
- 质量检查、批量任务与导出均受套餐权益和项目权限双重校验。
