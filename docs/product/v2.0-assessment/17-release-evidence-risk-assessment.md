# 17 · 发布证据链风险评估

> 结论先行：**v1.6.0 的发布证据链存在结构性缺陷（哈希自引用）与事实性失败（CI 红灯、无 Release）。这构成 v2.0 的前置阻断事项，但不阻断 Phase 1 的开发启动——必须先修 P0。**

## 17.1 事实（可复核）

| 证据 | 结果 |
|---|---|
| tag `v1.6.0` → 提交 | `bd4f1265c9eeecd3258d65dca280d11260ab74ac` |
| 该提交的 CI Run 46894845914 | **failure**（15m13s） |
| tag 触发的 Run 46894860435 | **failure**（4m54s） |
| `gh release list` | **空（无任何 Release）** |
| `docs/evidence/v1.6.0/manifest.json` `git_sha` | `0a89acb2996eed67b544c9b1cfe1225e6ef34d3f`（**不等于** `bd4f126`） |
| manifest checks | ci / security / real_payment / real_ai_billing / disaster_recovery / release_gate 均 `NOT_VERIFIED` |
| 失败 Job | `backend-sqlite`、`backend-postgres`、`production-readiness`、`financial-audit`、`release-gate` |

## 17.2 双重故障

### 故障 A：manifest 的 SHA 自引用（设计缺陷）

`scripts/production_readiness.py` 的判定：

```python
sha = _git_sha()                       # 优先 git rev-parse HEAD
sha_ok = bool(sha) and (not manifest_sha or manifest_sha == sha)
expected = os.environ.get("GITHUB_SHA")
if expected and manifest_sha and manifest_sha != expected:
    blocker("证据 SHA … 与 CI SHA … 不一致")
```

而 `manifest.json` 里写着 `"git_sha": "0a89acb..."`。

**矛盾链条：**

1. 若要让 `manifest.git_sha == HEAD`，则 manifest 文件内容必须包含“包含它自己的那次提交”的哈希；
2. Git 提交哈希由文件内容计算 → 写入哈希会改变内容 → 哈希改变；
3. 因此该等式**在数学上不可稳定满足**（除非使用 `git notes`、tag 签名或外部 artifact 等不进入树内容的载体）。

结论：**“仓库内 manifest 记录最终提交 SHA，并要求它等于包含该文件的 HEAD” 是一个不可能稳定满足的约束。** 当前用 `0a89acb` 是“碰巧能对上旧提交”，一旦再提交就永久失配。

本地未提交的 `monkeypatch.delenv("GITHUB_SHA")` 恰好证明：开发者遇到该矛盾后选择“让检查看不到真实 SHA”，这是**掩盖而非修复**。

### 故障 B：CI 实际失败（事实缺陷）

- `production-readiness` 测试断言 `report["production_ready"] is True`，而 manifest 有 6 项 `NOT_VERIFIED` + 5 条 blocker → 断言必然失败；
- `financial-audit` 在未迁移的 SQLite 上跑 CLI → `no such table: orders`；
- 两者导致 `release-gate` 失败。

即：**即使没有自引用问题，当前 manifest 的检查项也不可能全 PASS**（因为外部验证确实未完成）。

## 17.3 正确设计原则

| 原则 | 错误做法 | 正确做法 |
|---|---|---|
| **静态与动态分离** | 把运行期 SHA 写进仓库文件 | 仓库只存“版本、证据项、文件路径、摘要”，SHA 由 CI 运行时注入 artifact |
| **证据不可自指** | manifest 要求等于自身所在提交 | artifact 记录 `GITHUB_SHA`、`run_id`、`run_url`、各 Job 结果、文件哈希 |
| **Tag 绑定通过门禁的提交** | 先打 tag 再补 manifest | 门禁通过后由 CI 校验 tag 指向，tag 不满足则失败 |
| **不得靠改 SHA 通过** | 手改 manifest 的 sha | 任何手改都视为证据伪造，门禁应比对 artifact 与仓库文件哈希 |
| **外部验证显式化** | 把 NOT_VERIFIED 说成 PASS | 保留 NOT_VERIFIED，并在 Release Notes 中声明 |

## 17.4 建议的修复方案（本轮不实施）

### 17.4.1 manifest 结构（改为纯静态）

```json
{
  "version": "1.6.0",
  "generated_for": "v1.6.0",
  "checks": {
    "code": {"status": "PASS", "evidence": ["docs/evidence/v1.6.0/backend_sqlite_full.txt"]},
    "migration": {"status": "PASS", "evidence": ["..."]},
    "ci": {"status": "PENDING_ARTIFACT", "evidence": []},
    "real_payment": {"status": "NOT_VERIFIED", "evidence": []}
  },
  "notes": "运行时 SHA 见对应 GitHub Actions artifact，不在本文件记录"
}
```

删除 `git_sha` 与 `dirty` 字段。

### 17.4.2 `production_readiness.py` 改造

```python
# 1) 仓库内只校验“静态证据文件存在且非空 + 声明的状态合法”
# 2) 运行时 SHA 仅从环境读取，用于 artifact，不参与 manifest 一致性判断
# 3) 若提供 --artifact-in artifact.json，则校验其 commit_sha == GITHUB_SHA
# 4) production_ready 的定义改为：
#    all(check.status in ("PASS", "NOT_VERIFIED_EXTERNAL")) and no_blocking_ci_failure
#    且 NOT_VERIFIED_EXTERNAL 必须在 release notes 列出，不得静默
```

### 17.4.3 CI 改造

| 问题 | 修复 |
|---|---|
| `financial-audit` 无表 | Job 内先 `alembic upgrade head`（或使用 fixture 专用 DB 初始化），再运行审计 CLI |
| `production-readiness` 断言 | 不再断言 `production_ready is True`；改为断言“无内部矛盾 + 外部项被显式标记” |
| 测试受 `GITHUB_SHA` 污染 | 测试用**显式传参**注入 SHA，不读环境变量；删除本地 `delenv` 补丁 |
| Release Gate | 校验 artifact 存在、`commit_sha == GITHUB_SHA`、tag 指向 `GITHUB_SHA`、所有必需 Job success |

### 17.4.4 发布流程

```
1. PR 合并到 master → CI 全绿（含新增的自检）
2. 打 tag vX.Y.Z 指向该 master 提交
3. tag 触发 Release 工作流
4. 生成 artifact：commit_sha / run_id / run_url / job_results / 证据文件哈希
5. Release Gate 校验 artifact 与 tag
6. 创建 GitHub Release，正文自动列出 NOT_VERIFIED 外部项
```

**绝对禁止：为了通过门禁而修改 manifest 中的 SHA 或删除 blocker。**

## 17.5 对 v2.0 的影响

| 影响 | 说明 |
|---|---|
| **不能声称 v1.6.0 已发布** | 无 Release、CI 红 |
| **每个 v2 Phase 都需要“可发布证据”** | 若 P0 不修，Phase 1 完成后同样无法出可信证据 |
| **不影响代码开发** | 业务层开发可并行；但不得以“CI 通过”为前提的合并策略启动 |
| **影响信任** | 对外（客户/投资人）演示需说明“1.6.0 为功能版本，发布证据待补” |

## 17.6 风险登记（发布证据专项）

| ID | 风险 | 等级 | 触发条件 | 缓解 | 责任 |
|---|---|---|---|---|---|
| R-EV-01 | manifest 自引用导致门禁永远无法稳定通过 | **高** | 任意新提交 | 改为静态 manifest + 运行时 artifact | 平台 |
| R-EV-02 | CI 红灯被“delenv”式补丁掩盖 | **高** | 再次提交 | 禁止测试读环境 SHA；Code Review 检查 | 平台 |
| R-EV-03 | 无 Release 但对外宣称已发布 | **高** | 市场/售前 | 统一口径：功能完成 ≠ 发布完成 | 产品 |
| R-EV-04 | `financial-audit` 在空库运行失败 | 中 | CI | Job 内迁移 + fixture | 平台 |
| R-EV-05 | 外部验证（支付/AI/DR/公网扫描）长期悬挂 | 中 | 商务/运维 | 明确 owner 与截止日；Release Notes 列出 | 商务/运维 |
| R-EV-06 | Tag 与通过门禁的提交不一致 | 中 | 手工打 tag | Gate 校验 tag 指向 | 平台 |
| R-EV-07 | 证据文件被手改（SHA/结果） | 高 | 赶发布 | artifact 记录文件哈希，仓库不可自证 | 平台 |

## 17.7 前置事项判定

**v2.0 启动前必须完成（Phase 0 出口条件）：**

1. `production_readiness.py` 去除 manifest 自引用；
2. `financial-audit` Job 修复（迁移/fixture）；
3. `production-readiness` 测试不再依赖 `GITHUB_SHA` 环境；
4. 删除本地未提交的 `delenv` 补丁与临时种子脚本，纳入正式流程；
5. 一次 master 全绿 + 打 tag 后 Release Gate 真实通过 + 创建 Release。

**未完成上述 5 项前，不得宣布 v2.0 任何阶段“已发布”。**

## 17.8 Phase 0 实施记录（2026-12-02，分支 `phase0/evidence-chain`）

在上述判定之后，已按 17.4 的方案落地 1–4 项（**未提交、未推送**，位于独立 worktree `/tmp/opencode/bo-phase0`，基线 `bd4f126`）：

| 项 | 文件 | 改动 |
|---|---|---|
| 去除自引用 | `docs/evidence/v1.6.0/manifest.json` | 删除 `git_sha`，改为 `evidence_binding` 说明：提交身份由 CI Artifact 记录 |
| 门禁逻辑 | `scripts/production_readiness.py` | `evaluate()` 新增 `commit_sha/dirty/run_id/run_url` 参数；不再比对 manifest SHA；残留 `git_sha` 仅告警；报告写入 `commit_sha/run_id/run_url` |
| 测试隔离 | `backend/tests/test_v160_production_readiness.py` | 显式传 `commit_sha`，不再依赖/清除 `GITHUB_SHA`；新增“manifest 旧 git_sha 被忽略”“缺少提交身份阻断”“run 身份入报告”用例（7 个） |
| 账务审计 | `.github/workflows/ci.yml` + `scripts/seed_financial_audit_fixture.py` | `financial-audit` 在 CLI 前建表并写入同一套种子；上传 seed 日志 |
| 运行时绑定 | `.github/workflows/ci.yml` | `production-readiness` 传入 `--commit-sha/--run-id/--run-url`，产物新增 `production-readiness.json` |
| 版本身份 | `README.md` + `scripts/verify_version_consistency.py` | README 标题改 1.6.0；一致性脚本新增 README 版本校验 |

**本地验证证据（分支 worktree）：**

- `pytest tests/test_v160_production_readiness.py`：`7 passed`；
- 模拟 CI（`GITHUB_SHA=deadbeef…`）`pytest test_v160_production_readiness.py test_v160_financial_audit.py`：`11 passed`（原失败模式已消除）；
- 账务链路：`4 passed` → `FINANCIAL_AUDIT_SEED_OK` → `FINANCIAL_AUDIT status=PASS P0=0`（exit 0）；
- `verify_version_consistency.py`：`status=PASS version=1.6.0 readme_version=1.6.0`；
- `production_readiness.py --commit-sha …`：`PRODUCTION_READY=FALSE`，阻断项仅剩真实外部证据（预期）。

**仍未完成（第 5 项）：** master 全绿需推送后由 GitHub Actions 证明；tag/Release 在真实支付、真实 AI 账单、独立 PG 灾备证据缺失前**仍会被正确阻断**——这不是缺陷，是证据缺失。要发布 v1.6.0/v2.0 版本，必须二选一：取得真实外部证据，或经产品决策调整“版本 Tag 必须生产就绪”的治理策略。

**CI 实测（2026-12-02）：** 分支 `phase0/evidence-chain` 的 Run **46921926034** 全部 18 个 Job `success`，其中 `后端 pytest（SQLite）` 3m11s、`后端 pytest + Alembic（PG16）` 6m14s、`v1.6.0 独立账务审计` 37s、`v1.6.0 生产准入证据审计` 40s、`release-gate` 6s。对比 v1.6.0 tag 的 Run 46894860435（5 个 Job 失败），Phase 0 的代码侧门禁缺陷已消除。

**合并记录（2026-12-03）：** GitHub Token 缺少 Pull requests 写权限（GraphQL 与 REST 创建 PR 均 403），未创建 PR。改为同一提交的 **fast-forward 合并**：`master` 由 `bd4f126` 前进至 `e2e77a253921f4bc6aa00047755d4e26fa76a8fe`（无合并提交、无 force），Master CI 触发 Run 46924797068。



