# 数据库初始化说明

生产环境**不手写建表 SQL**：表结构以 SQLAlchemy 模型为唯一来源，由 Alembic 迁移脚本
`backend/alembic/versions/d0ffcfa1034e_initial_schema.py` 管理。

## 初始化步骤

1. 确认 `DATABASE_URL` 指向空数据库（PostgreSQL 示例）：

   ```bash
   export DATABASE_URL='postgresql+psycopg://zhuxu:密码@127.0.0.1:5432/zhuxu'
   ```

2. 在 `backend/` 目录执行迁移：

   ```bash
   cd backend
   alembic upgrade head
   ```

3. 启动后端。应用启动时的 `init_db()` 仅用于本地开发幂等建表，生产以迁移为准。

## 首个管理员

数据库初始化后通过 `POST /api/v1/auth/register` 注册**第一个用户**，系统会自动赋予
`system_admin` 角色；后续注册用户均为普通用户。注册完成后用该账号登录并运行
`scripts/import_templates.py` 导入 starter 模板。

## 可选扩展

如项目所在地要求数据库层面的审计或全文检索扩展，请在 DBA 审核后单独编写 SQL 迁移，
不要直接修改业务表；本 MVP 不预置任何扩展依赖。
