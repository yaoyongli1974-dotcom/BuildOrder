# 测试与验收

## 1. 后端测试（真实依赖，无 Mock）

```bash
cd backend
source .venv/bin/activate        # 或先 python3 -m venv .venv && pip install -r requirements.txt
pytest -q
```

`backend/tests/test_e2e.py` 覆盖完整业务闭环：注册（首用户管理员）→ 登录 → 创建模板 →
创建项目 → 工程结构 → 资料目录 → 创建资料与自动填充 → 保存与版本 → 并发冲突（409）→
校验 → 复制/移动 → 导出 XLSX/PDF → 附件上传下载 → 审计日志。测试使用独立的
`test_zhuxu.db`，不会碰生产数据；全程走真实 API 与真实数据库/文件/PDF。

其他测试：
- `test_security.py`：认证、项目隔离与角色、模板校验/版本、输入与文件安全、审计脱敏（5 例）。
- `test_pdf_pagination.py`：70 行超长中文、多页、横向 A4、重复表头、长文本换行（1 例）。
- `test_auth_hardening.py`：刷新令牌轮换与重放撤销全部会话、生产首管理员令牌三态、上传流式限额（4 例）。
- `test_postgres_concurrency.py`：真实 PostgreSQL 下两线程并发保存，断言恰好一个 200、一个 409，
  版本号不重复（1 例；SQLite 下跳过）。
- `test_formula_engine.py`：14 例——算术/聚合/Decimal 精度、类型/除零/空值、循环与依赖失败、
  越界、恶意表达式、长度/深度/参数/区域/引用上限、结构校验。
- `test_v12_governance.py`：4 例——治理元数据筛选/私有隔离/生命周期/历史资料、公式计算与安全、
  规则分级/坐标定位/完成与导出阻断、迁移预览/映射/事务/回滚/历史兼容/审计。
- `test_postgres_concurrency.py`：v1.2 增加并发模板迁移，两线程仅一个成功。
- `test_layout_engine.py`：v1.1 表格引擎 5 例——15 张 starter 模板校验、资料级 `__layout`
  往返与非法布局拒绝、旧 `__merges` 重叠兼容、XLSX 合并/数值/日期/标题行/页脚、
  PDF 多页/重复表头/页码总页数/非合并长文本完整绘制、表格级校验规则、非法 `table_rules`
  在模板创建阶段被拒绝。

结果基线：SQLite **34 passed, 2 skipped**；PostgreSQL 16 **36 passed**。

## 2. 模板校验

```bash
python3 scripts/validate_templates.py
# 指定文件
python3 scripts/validate_templates.py templates/starter/tpl-base-001.json
```

检查项：JSON Schema（Draft 2020-12）、后端 API 的全部阻断规则、跨字段约束、编码唯一、
`source_note` 合规说明、示例值「示例」前缀、不得预置验收结论。
若环境安装了 `jsonschema`，会额外执行严格 Schema 校验；未安装时使用内置轻量校验，
两条路径覆盖同一批关键规则。

## 3. 模板导入联调

启动后端并注册管理员后：

```bash
python3 scripts/import_templates.py --base-url http://127.0.0.1:8000 \
    --username <管理员用户名> --password <密码>
```

首次执行应显示 15 个 `[ OK ]`；再次执行应全部 `[SKIP]`，退出码 0。
失败时输出 `[FAIL]` 及错误信息并以退出码 1 结束。

## 4. 前端 typecheck / test

```bash
cd frontend
npm install
npm run typecheck
npm run test
npm run build
```

`frontend/tests/` 共 14 个测试文件、75 个用例，覆盖：格式化与表格坐标、API 客户端错误与
认证头、登录状态持久化、受保护路由与角色、通用 UI 状态、登录表单校验与成功跳转、
项目列表真实数据与空状态、模板列表、资料目录树、表格渲染/合并/编辑/打印配置、
版本历史快照；v1.1 增加行列增删移动、合并拆分、A1 引用重映射、序列化往返、结构操作；
v1.2 增加模板筛选元数据、公式单元格渲染/错误、迁移预览差异与执行按钮；
`npm run lint`（ESLint 9 + TypeScript/React Hooks）为 CI 门禁。
不修改入参、500×100 上限拒绝、编辑器结构变更写入 `__layout` 与保存 payload。
测试使用 jsdom + Testing Library，不依赖后端，也不把接口失败当作通过。

## 5. CI

`.github/workflows/ci.yml` 包含 8 个 job，`release-gate` 汇总全部结果：

| job | 内容 |
| --- | --- |
| `backend-sqlite` | SQLite 全量 pytest（开发兼容路径） |
| `backend-postgres` | 真实 PostgreSQL 16：全新迁移、`alembic check`、全量 pytest（含并发锁）、降级/再升级 |
| `migration-sqlite` | SQLite 上 upgrade → downgrade → upgrade → check |
| `templates` | 15 张 starter 模板 Schema 与合规校验 |
| `frontend` | Node 20：`npm ci` → typecheck → test → build |
| `security` | pip-audit、bandit、npm audit（high/critical）、gitleaks |
| `docker-compose` | 真实构建并启动 Compose，健康检查、首管理员初始化、模板导入、写入资料/附件、Nginx 代理下载附件、非 root 与数据卷检查、重启 backend/db 后数据持久化 |
| `release-gate` | 任一关键 job 非 success 即失败，作为分支保护必需检查 |

Docker 冒烟使用 `scripts/ci_smoke.py`（bootstrap/seed/verify）与 `scripts/import_templates.py`，
不使用 Mock；失败时自动输出容器日志。

## 6. 手工验收清单（MVP）

- [ ] `/health` 返回 `{"status":"ok",...}`
- [ ] 首个注册用户角色为 `system_admin`，第二个为 `user`
- [ ] 15 张 starter 模板全部导入成功且重复导入全部跳过
- [ ] 用已发布模板创建资料，autofill 字段正确带入项目/结构信息
- [ ] 旧资料（仅 `__merges`）可正常打开、编辑、保存、导出
- [ ] 必填与规则校验生效；版本冲突返回 409 且不覆盖他人修改
- [ ] 保存产生版本记录，历史版本可恢复
- [ ] XLSX / PDF 导出文件可下载且内容非空
- [ ] 编辑器插入/删除/移动行列后保存、刷新、撤销/重做均保持结构
- [ ] 合并/拆分受边界、重叠、跨表头、2000 格限制
- [ ] PDF 多页时表头重复、页码/总页数正确，长文本不截断；XLSX 合并与行列尺寸一致
- [ ] 附件上传、下载、删除与审计日志可用
- [ ] 备份生成 `manifest.txt`，`restore.sh --latest` 能校验并恢复（测试库上验证）
- [ ] Docker Compose 启动后 `http://127.0.0.1:8080` 可访问，`/api/...` 可代理到后端

## 7. 故障排查

- 登录 401：检查用户名/密码与令牌是否过期（access 默认 30 分钟，可用 refresh 轮换）；
- 创建模板 422：查看 `error.details`，对照 `docs/api.md` 的模板结构规则；
- 创建资料 404 `TEMPLATE_VERSION_UNAVAILABLE`：模板版本未发布（`publish=true`）；
- 导出/上传失败：检查 `UPLOAD_DIR` 权限与磁盘空间；
- PostgreSQL 连接失败：检查 `DATABASE_URL`、容器健康状态与 `pg_isready`。

## v1.3 新增验证

### 后端

- `test_formula_incremental.py`：依赖图、拓扑、区域引用、随机差分 Oracle、错误传播/恢复、上下文失效、循环；
- `test_v13_incremental_api.py`：真实保存链路 full/incremental、结果一致性、公式覆盖、历史快照、恢复；
- `test_v13_review.py`：并行/顺序会签、退回/拒绝、自审限制、内容冻结、越权、审计；
- `test_v13_migration_jobs.py`：只读评估、幂等、成功/冲突隔离、取消/重试/恢复、跨工程越权；
- `test_v13_organizations.py`：组织/邀请/跨组织隔离/配额/细粒度导出权限；
- `test_v13_storage_ops.py`：内容魔数、缺失/孤儿/大小/Hash、安全删除、健康/指标/告警。

本机结果：`58 passed, 2 skipped`（SQLite；PG 并发用例标注跳过）。

### 前端

- `sheet-virtualization.test.tsx`：渲染窗口、滚动切换、跨窗口合并、懒编辑、TSV 粘贴/复制；
- `review-tasks.test.tsx`：审核待办/空状态；
- 原有表格、编辑器、迁移、权限页面测试保持通过。

本机结果：`84 passed`。

### 真实浏览器性能

使用 Playwright Chromium 对 500×100、1000×100、5000×50 资料测量 DOM、Heap、滚动 FPS、输入/粘贴/保存延迟，详见 `docs/v1.3-performance-report.md`。

### 备份恢复

`bash scripts/drill_sqlite_restore.sh` 真实执行备份、篡改、恢复、SQLite integrity_check 与附件校验，输出 `SQLITE_RESTORE_DRILL=PASS`。PostgreSQL 恢复演练需验收环境执行。
