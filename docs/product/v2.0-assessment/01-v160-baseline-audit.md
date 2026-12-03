# 01 · v1.6.0 最新主线基线审计

> 本文记录本轮审阅的真实 Git 与 CI 状态。所有结论只引用可复核的命令输出与 GitHub Actions 运行记录；版本号不作为基线证据。

## 1.1 仓库与分支

| 项目 | 值 |
|---|---|
| Repository | `git@github.com:yaoyongli1974-dotcom/BuildOrder.git` |
| Remote | `origin`（fetch/push 同上） |
| 审查分支 | `master` |
| 工作目录 | `/home/yao/project/BuildOrder` |
| 审查时间 | 2026-12-02 |

## 1.2 提交基线（实际 SHA）

```
$ git rev-parse HEAD
bd4f1265c9eeecd3258d65dca280d11260ab74ac

$ git fetch origin && git rev-parse origin/master
bd4f1265c9eeecd3258d65dca280d11260ab74ac

$ git log --oneline --decorate -3
bd4f126 (HEAD -> master, tag: v1.6.0, origin/master) merge: v1.6.0 commerce hardening and production gates
8c9794f (feature/v1.2-standard-governance) feat(v1.6.0): harden payment sandbox, financial audit, DR and release gates
0a89acb (origin/feature/v1.2-standard-governance) docs(v1.5.6): add technical implementation, acceptance and risk register
```

**结论：本地 HEAD 与远程 master 一致，且等于 tag `v1.6.0` 指向的提交。**

## 1.3 与任务书已知提交的关系

```
$ git merge-base --is-ancestor 8c9794f3d4544b6466fe3648656d08bb44e6f136 HEAD  → 是祖先
$ git merge-base --is-ancestor bd4f1265c9eeecd3258d65dca280d11260ab74ac HEAD  → 是祖先（本身）
```

- `8c9794f`（v1.6.0 功能提交）是 `bd4f126` 的第一父提交。
- `bd4f126` 为合并提交，tag `v1.6.0` 打在该合并提交上。
- 除 `v1.6.0` 外仓库无其他 tag（`git tag -l` 输出仅 `v1.6.0`）。

## 1.4 工作区状态（存在未提交修改，已保护，未做任何变更）

```
$ git status --short
 M .github/workflows/ci.yml
 M backend/tests/test_v160_production_readiness.py
 M docs/evidence/v1.6.0/backend_sqlite_full.txt
?? scripts/seed_financial_audit_fixture.py
```

| 文件 | 性质 | 内容摘要 | 处置 |
|---|---|---|---|
| `.github/workflows/ci.yml` | 未提交修改（+1 行） | `financial-audit` job 中新增 `python ../scripts/seed_financial_audit_fixture.py` | **未改动、未提交**；见 01.6 的对应缺陷 |
| `backend/tests/test_v160_production_readiness.py` | 未提交修改（+1 行） | 新增 `monkeypatch.delenv("GITHUB_SHA")` | **未改动**；该修改是绕过而非修复自引用缺陷 |
| `docs/evidence/v1.6.0/backend_sqlite_full.txt` | 未提交修改（−23 行） | 删除 23 行历史 pytest 输出 | **未改动** |
| `scripts/seed_financial_audit_fixture.py` | 未跟踪新文件 | 账务审计种子脚本 | **未改动、未纳入** |

处置原则：本轮为只读审计，未执行 `stash` / `checkout` / `reset` / `clean`，未提交，未合并，未打 Tag，未创建 Release。

> 注意：本地存在未提交修改意味着**任何本地 `production_readiness.py` 运行结果都会因 `dirty_worktree` 被判定为不可作为证据**（脚本 `_git_dirty()` 逻辑）。这本身是正确设计，但需与本轮文档交付（新增 `docs/product/` 文件）区分：本任务书要求新增文档，因此本轮结束时工作树必然是 dirty 状态，不得据此声称发布就绪。

## 1.5 版本与迁移一致性

| 检查项 | 事实 |
|---|---|
| 后端 `FastAPI(version=...)` | `1.6.0`（`backend/app/main.py`） |
| 后端 `/health`、`/` 返回 version | `1.6.0` |
| 前端 `package.json` version | `1.6.0` |
| Alembic 迁移数量 | 9 个 revision，单一线性链 |
| Alembic head | `a1b2c3d4e5f9`（`v1_5_6_ai_billing`） |
| v1.6.0 是否新增迁移 | 否（manifest 亦声明“v1.6.0 无新增迁移”） |
| `README.md` 标题 | 仍为 **v1.3**（“筑序 · 建筑资料云（v1.3）”） |

**发现（低危，真实性影响中）：** README 首行版本与产品实际版本（1.6.0）不一致。`docs/evidence/v1.6.0/version_consistency.json` 记录为 PASS 且 `docs_count: 6`，说明该一致性脚本只覆盖后端/前端/lock/manifest/部分文档，未覆盖 README 标题。这不影响运行，但削弱“版本身份”可信度，应在 Phase 0 一并修正。

## 1.6 最新主线 CI 与发布证据：**失败**

GitHub Actions 实际运行（`gh run list` / `gh run view`）：

| Run ID | 触发 | 提交 | 结论 | 时长 |
|---|---|---|---|---|
| 46894860435 | push **refs/tags/v1.6.0** | bd4f126 | **failure** | 4m54s |
| 46894845914 | push master | bd4f126 | **failure** | 15m13s |
| 46878458631 | push feature/v1.2-standard-governance | 0a89acb | success | 4m42s |

`gh release list` → **空，仓库不存在任何 GitHub Release。**

### 失败 Job（两次运行一致）

| Job | 结论 | 失败原因（日志原文摘录） |
|---|---|---|
| 后端 pytest（SQLite） | failure | `assert report["production_ready"] is True` → `AssertionError`（`tests/test_v160_production_readiness.py:42`） |
| 后端 pytest + Alembic（PG16） | failure | 同上 |
| v1.6.0 生产准入证据审计 | failure | `FAILED tests/test_v160_production_readiness.py::test_all_required_pass_with_evidence_is_production_ready` |
| v1.6.0 独立账务审计 | failure | `FINANCIAL_AUDIT_ERROR OperationalError: ... no such table: orders` |
| release-gate | failure | 依赖上述 Job，`needs` 结果非 success |

通过的关键 Job（两次运行一致）：`commerce-tests`、`payment-sandbox`、`security-hardening`、`tenant-ai-tests`、`disaster-recovery-tests`、`storage-s3`、`migration-sqlite`、`backup-restore-sqlite`、`backup-restore-postgres`、`templates`、`frontend`、`browser-e2e`、`security`、`docker-compose`。

### 结论

**tag `v1.6.0` 指向的提交未通过 CI，Release Gate 未通过，且不存在 Release。** 因此：

- 不得声称 v1.6.0 已发布或已通过发布门禁；
- 仓库内 `docs/evidence/v1.6.0/manifest.json` 的本地 PASS 项不能替代该提交的 Actions artifact；
- 该问题已构成 v2.0 的**前置修复事项**（详见 `17-release-evidence-risk-assessment.md`）。

## 1.7 本轮审查范围与限制

| 已审查 | 方法 |
|---|---|
| Git 基线、tag、工作区 | 只读 git 命令 |
| CI/Release 真实状态 | `gh run list/view`、`--log-failed` |
| 后端模型/服务/API | 逐文件阅读 `backend/app/**` |
| 前端路由与页面 | 阅读 `frontend/src/App.tsx`、`pages/`、`tests/`、`e2e/` |
| 数据库迁移 | 阅读 9 个 alembic revision 的 revision/down_revision 链 |
| 模板资产 | 阅读 `templates/starter/*.json` 字段 |
| 筑业公开能力 | 抓取 `http://www.zhuyew.cn/` 首页文本（HTTPS 握手失败，HTTP 可访问） |

| 未审查/未验证 | 原因 |
|---|---|
| 生产数据库真实数据 | 无生产访问权限 |
| 真实支付沙箱、真实 AI 账单 | 无密钥/商户授权 |
| 公网安全扫描结果 | 未执行 |
| 筑业软件内部实现 | 仅有官网公开宣传，不得据此推断实现 |
| DB61/T 5121-2025 官方原文 | 仅公开检索命中标题，未取得官方公告页面 |

本轮未运行测试套件（CI 已给出失败结论，本地运行无法改变该结论）。所有“能力”判断以代码路径为准，不以测试存在为准。
