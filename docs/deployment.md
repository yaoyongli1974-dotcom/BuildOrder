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
