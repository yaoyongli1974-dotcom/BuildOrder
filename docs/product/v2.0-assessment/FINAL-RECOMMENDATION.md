# 最终建议：FINAL-RECOMMENDATION

## 0. 审查身份（不可省略）

| 项 | 值 |
|---|---|
| 仓库 | `git@github.com:yaoyongli1974-dotcom/BuildOrder.git` |
| 审查分支 | `master` |
| **实际审查 SHA** | **`bd4f1265c9eeecd3258d65dca280d11260ab74ac`** |
| `origin/master` | 同 SHA（fetch 后一致） |
| tag `v1.6.0` | 指向同 SHA |
| v1.6.0 功能提交 | `8c9794f3d4544b6466fe3648656d08bb44e6f136`（`bd4f126` 第一父提交，已确认祖先） |
| 工作区 | **不干净**（详见 §9），未做任何 stash/reset/commit/merge/tag/release |
| CI 实际状态 | **failure**（master 与 tag 两次运行均失败，无 Release） |
| 本轮代码改动 | **无**；仅新增 `docs/product/v2.0-assessment/` 文档 |

## 1. v1.6.0 最新主线真实具备哪些能力？

一句话：**一个成熟度很高的“模板驱动资料编制工具 + 平台治理底座”。**

- A 级（16 项，按 03 矩阵行计；批量导入计入资料编制链路）：认证、组织/成员、多租户隔离、项目角色、配额订阅、审计、附件与存储、支付/退款/订阅、模板与版本治理、模板审核会签、表格编辑、公式引擎、规则校验、资料版本/恢复、PDF/XLSX 导出、资料目录应用。
- B 级（8 项）：工程结构树、批量生成、质量检查（字段级）、工程工作台、财务审计（CI 失败）、AI 建议（范围窄）、自动填充（字段受限）、灾备（外部未验证）。
- C/D/E：台账、施工部位、资料关联、发布门禁、检验批、材料、试验、工序、计划、资料审核、签认、组卷、移交。

证据见 `03-current-system-capability-matrix.md`、`02-v160-asset-inventory.md`。

## 2. 哪些能力已形成完整业务闭环？

**只有“单份资料的创建—编辑—校验—版本—导出”这一条微观闭环是完整的（A）。**

宏观业务闭环（工程→计划→编制→验收→审核→归档）**一条都不完整**。模板审核是“模板”的闭环，不是“资料”的闭环。

## 3. 哪些只是技术基础或局部功能？

- 工程结构树：只是通用树 CRUD，无分部分项语义（B）。
- 资料目录：只是分类挂载，无必填数量/模板/条文（B）。
- 批量生成：由人指定模板+数量（B）。
- 质量检查：字段级/重复/版本漂移，无“应做未做”（B）。
- 工作台：待办由资料状态反推，不是计划任务（B）。
- `DocumentRelation`：只在复制资料时写 `copy`，无 API/无前端（C，死字段）。
- `Document.workflow_state`：注释明确“MVP 不使用”（预留）。
- 检验批/材料/试验：只有 3 个“示例（非法定标准）”模板（D）。

## 4. 当前用户能否从创建工程走到竣工资料交付？

**不能。** 可走到“逐份编制并导出 PDF”，但：

- 不知道“该做哪些资料”（无标准、无计划）；
- 不能按工序产生资料；
- 不能验收、审核、整改、签认；
- 不能组卷、生成卷内目录、移交。

断点见 `04-current-user-workflow.md`（10 个 ⛔）。

## 5. 与筑业的核心业务差距是什么？

**产品主语不同：筑业的产品对象是“工程/工序/验收”，筑序的产品对象是“资料/模板”。**

筑业的护城河是“地区×专业×标准的资料知识库 + 验评划分规则 + 归档移交规范”（公开证据 E3/E4/E7/E8），筑序在此三处基本空白。编辑器与公式引擎已够用。详见 `05-zhuyie-business-benchmark.md`（21 项对标：A 3 / B 3 / C 3 / D 4 / E 8）。

## 6. 工程结构、施工工序、资料计划之间是否已建立真实关系？

**没有。**

- 工程结构存在（`project_structure_nodes`），但 `node_type` 是自由字符串；
- 施工工序**不存在**（全仓无模型/表/API/页面）；
- 资料计划**不存在**（工作台待办 = draft/editing 资料）；
- 三者之间零外键、零服务调用。

目标关系见 `10-domain-model.md` 10.3（工序→结构节点，规则→目录，计划项→资料）。

## 7. 检验批、材料、试验、原始记录是否具有真实业务关联？

**没有。**

- 检验批/材料/试验仅有示例模板（`tpl-qua-005`、`tpl-mat-004`、`tpl-trn-014`），无实体表；
- 原始记录可当普通资料填，但与检验批无关联；
- `InspectionBatch`/`MaterialRecord`/`TestRecord`/`AcceptanceRecord` 全为新增（P4）。

设计见 `09-business-process-design.md` 闭环 C、`11-database-er-design.md` P4 DDL。

## 8. 审核、整改、签认、归档是否形成完整流程？

**没有。**

- 资料审核：无（`TemplateReview` 外键指向 `template_reviews`，仅模板）；
- 整改：无轮次/意见；
- 签认：无（且不得宣称电子签名效力）；
- 归档：只有 zip 打包（`export_batches`），无卷/卷内目录/档号/移交。

设计见闭环 D（四步链 + 版本锚定 + 业务确认）。

## 9. 哪些 v1.6.0 技术资产可直接复用？

见 `02-v160-asset-inventory.md` 2.8「受保护清单」9 项：

1. 支付适配器验签/重放/unknown 语义；
2. 订单-支付-退款-订阅状态机与幂等；
3. 财务审计只读与金额不变量；
4. AI 计费预算/成本/request_id 幂等；
5. 安全头/限流/请求上下文中间件；
6. 发布门禁“缺证据必须阻断”原则（实现需修）；
7. 权限三级校验链；
8. 公式引擎与缓存绑定；
9. 资料版本与迁移追溯。

外加：表格编辑器、模板 Schema/版本、规则引擎、附件/S3、导出、审计、目录应用、批量生成任务框架。

## 10. 哪些业务模块需要扩展？

| 模块 | 扩展方式 |
|---|---|
| `projects` | +region_code / professional_category / standard_set_id |
| `project_structure_nodes` | 受控 node_type + attributes + path + archived |
| `document_categories` | +required_qty / template_code / clause_refs / node_kind |
| `documents` | +plan_item_id / stage / doc_date / 启用 workflow_state / stale_review |
| `document_relations` | +relation_code / required / meta（激活死字段） |
| `templates` | +standard_id（保留 standard_code） |
| `catalog_templates` | +standard_id / region / professional |
| `project_members` | +business_role |
| `quality_*` | 承载完整性问题（新 rule_code） |
| `ai_suggestions` | +scope / sources / confidence |

## 11. 哪些能力确实需要新增？

按阶段：标准体系（P1）；工序/依赖/规则/计划/计划项/变更日志（P2）；检验批/材料/试验/验收、审核任务/记录、签认记录（P4）；组卷/卷内项（P5）。共 **20 张新表**（见 11.4），**不建 `ConstructionLocation`**（部位复用结构树）。

## 12. v2.0 第一轮最应该开发什么？

**顺序不可颠倒：**

1. **Phase 0（并行前置）**：修发布证据链自引用 + CI 转绿 + 真实 Release；
2. **Phase 1**：标准库 + 标准包 + 工程挂标准 + 结构受控 + 部位子树 + 目录语义化（陕西房建样板）；
3. **Phase 2**：工序 + 工序规则 + 资料计划 + 计划项 + 我的任务。

理由：没有标准就没有目录语义，没有目录语义就没有计划，没有计划就没有缺项与组卷。

## 13. 如何保证历史数据、模板、资料和 API 兼容？

见 `16-data-migration-and-compatibility.md`：

- 只加列/建表，不删列/表；
- `documents.status` 旧 4 值保留；
- `relation_type` 保留，`relation_code` 回填 `copy`；
- `node_type` 不清洗，`legacy` 标记；
- 旧目录 `required_qty=NULL` 不产生计划；
- 模板新版本不改历史资料（`DocumentMigration` 人工迁移）；
- API 不引入 `/v2`，旧端点/字段不变；
- 双模期（手工资料 vs 计划资料）明确台账口径；
- 每迁移带 `downgrade` + 校验 SQL + 备份。

## 14. 发布证据链是否存在影响后续开发/发布的风险？

**存在，且是高风险前置阻断。**

- manifest 内 `git_sha` 要求等于包含该文件的 HEAD，属**哈希自引用**，数学上不可稳定满足；
- 当前 `git_sha=0a89acb` ≠ 实际 tag 提交 `bd4f126`；
- tag `v1.6.0` 的 CI 实际 **failure**，`release-gate` 失败，**无 Release**；
- 本地未提交的 `monkeypatch.delenv("GITHUB_SHA")` 是掩盖而非修复；
- `financial-audit` 因 `no such table: orders` 失败。

修复方案见 `17-release-evidence-risk-assessment.md` §17.4（静态 manifest + 运行时 artifact + 测试显式传参 + Job 内迁移）。**Phase 0 未完成前，不得宣布任何阶段“已发布”。**

## 15. 四条核心闭环结论（摘要）

| 闭环 | 现状 | 目标关键 | 验收要点 |
|---|---|---|---|
| A 工程→结构→计划 | 仅“建工程/建树”，计划为 0 | 标准包 + 目录语义 + 计划生成 | 一次生成 ≥150 项、幂等、变更留痕 |
| B 工序→任务→编制 | 工序不存在，资料手动建 | 工序规则驱动计划项 | 工序开始自动产生任务、自动填充不写结论 |
| C 关联→验收→完整性 | `DocumentRelation` 死字段，验收无实体 | 7 类关联 + 以计划为基准的缺项 | required 缺失阻断、缺项数一致 |
| D 审核→整改→归档→交付 | 资料域全空白 | 四步链 + 版本锚定 + 签认 + 组卷 | 退回 round+1、移交只读、台账口径一致 |

## 16. 领域模型与架构结论

- **扩展优先**：9 处扩列 + 20 张新表；不动支付/财务/安全/公式/权限；
- **单树多义**：结构树承载“分部分项 + 部位”，受控类型，不建第二张部位表；
- **双模存储**：业务实体存结构化关键字段，表格存完整呈现，以 `source_document_id` 关联，避免双写；
- **状态机扩展**：`documents.status` 6 值 + `workflow_state` 6 值，旧值兼容；
- **API 增量**：`/api/v1` 不变，新增 `/plans`、`/processes`、`/approvals`、`/archive-volumes` 等。

## 17. 未核实事项（必须在后续跟踪）

| 项 | 状态 |
|---|---|
| DB 61/T 5121-2025 发布主体/日期/实施日期/适用范围 | 仅标题与编号部分核实，**官方原文未取得** |
| DB61/T 5057-2023 | **未能确认，疑编号有误**，不得入库 |
| GB 50300-2013 / GB/T 50328-2014 原文 | 未在库内核验（作参考依据） |
| 真实支付 Sandbox 交易 | NOT_VERIFIED |
| 真实 AI 供应商账单 | NOT_VERIFIED |
| 独立 PG 灾备演练与 RPO/RTO | NOT_VERIFIED |
| 公网安全扫描 / GitHub Ruleset | NOT_VERIFIED |
| 生产数据财务审计 | NOT_VERIFIED |
| 筑业内部分实现/算法/签章方式 | 仅有公开宣传，不得推断 |

## 18. 最终判定

### **CONDITIONAL PASS**

**满足 PASS 的部分：**

- 最新主线基线准确（实际 SHA 已记录，祖先关系已核）；
- 审查以真实代码路径为证据（模型/服务/API/前端/迁移/测试）；
- 筑业对标有可追溯公开来源，且明确区分“公开确认/操作可推/行业建议/未验证”；
- 功能成熟度判断有反驳证据表，未把模型/API 当闭环；
- 四条闭环设计完整（角色/页面/API/Service/模型/状态机/权限/异常/测试/验收）；
- 领域模型与 ER/API/前端/迁移文档相互一致；
- 路线可转化为开发任务（每阶段有验收标准与回滚）。

**未满足 PASS 的部分（故为 CONDITIONAL）：**

1. **发布证据链缺陷未修复**（自引用 + CI 红 + 无 Release），构成 Phase 0 前置阻断；
2. 陕西地方标准关键元数据未取得官方原文，DB61/T 5057-2023 疑误；
3. 外部验证（真实支付/AI 账单/独立 DR/公网扫描）仍为 NOT_VERIFIED；
4. 本轮未运行测试套件（CI 已给出失败结论），也未在生产/公网环境验证。

**这些不否定产品架构方向，但否定“v1.6.0 已发布/已验证”的表述。**

## 19. 本轮工作区与交付清单

### Git 状态（审查结束时）

```
 M .github/workflows/ci.yml                         （用户既有修改，未触碰）
 M backend/tests/test_v160_production_readiness.py  （用户既有修改，未触碰）
 M docs/evidence/v1.6.0/backend_sqlite_full.txt     （用户既有修改，未触碰）
?? scripts/seed_financial_audit_fixture.py          （用户既有未跟踪文件，未触碰）
?? docs/product/v2.0-assessment/                    （本轮新增，20 个文件）
```

未执行：`git add`、`commit`、`merge`、`tag`、`release`、`stash`、`reset`、`checkout`、`clean`。

### 新增文档（20 份）

| # | 文件 | 核心内容 |
|---|---|---|
| 01 | `01-v160-baseline-audit.md` | 真实 SHA、祖先关系、工作区、版本、CI 失败明细 |
| 02 | `02-v160-asset-inventory.md` | 资产分级、受保护清单、伪资产 |
| 03 | `03-current-system-capability-matrix.md` | A/B/C/D/E 40 行能力矩阵 |
| 04 | `04-current-user-workflow.md` | 架构图、9 屏路径、10 个断点 |
| 05 | `05-zhuyie-business-benchmark.md` | 证据分级、21 项对标、差距矩阵 |
| 06 | `06-product-gap-analysis.md` | 根因、功能域差距、四闭环定位、优先级 |
| 07 | `07-v2-product-positioning.md` | 定位、理念、六层架构、边界 |
| 08 | `08-v2-information-architecture.md` | 一级/项目内导航、三条主路径、关键页面结构 |
| 09 | `09-business-process-design.md` | 四条闭环全设计（含状态机/API/测试/验收） |
| 10 | `10-domain-model.md` | 限界上下文、聚合、10 组关系、值对象 |
| 11 | `11-database-er-design.md` | ER、扩列、21 表 DDL、索引、隔离 |
| 12 | `12-api-design.md` | 兼容矩阵、新增端点、错误码、权限链 |
| 13 | `13-frontend-workflow-design.md` | 页面级设计、组件复用、状态、测试 |
| 14 | `14-standard-and-template-governance.md` | 标准核实状态、标准包、模板生命周期、导入规则 |
| 15 | `15-ai-integration-design.md` | 8 类能力、输出分级、红线、护栏 |
| 16 | `16-data-migration-and-compatibility.md` | 受保护数据、阶段矩阵、校验 SQL、回滚 |
| 17 | `17-release-evidence-risk-assessment.md` | 自引用证明、修复方案、风险登记 |
| 18 | `18-v2-development-roadmap.md` | Phase 0–6（目标/模型/API/页面/验收/回滚） |
| 19 | `19-risk-and-compliance.md` | 8 条红线、20 项风险、签章边界 |
| 20 | `FINAL-RECOMMENDATION.md` | 本文 |

### 图表清单（文档内）

当前系统架构图（04）、当前用户流程图（04）、筑业业务流程图（05）、v2 目标业务图（07/09）、六层架构图（07）、信息架构图（08）、四条闭环图（09）、领域模型图（10）、ER 图（11）、状态机（09）、功能成熟度矩阵（03）、产品差距矩阵（05/06）、API 兼容矩阵（12）、数据迁移矩阵（16）、Phase 0–6 路线图（18）。

## 20. 下一步建议（按顺序）

1. **批准 Phase 0**：修 manifest 自引用、CI 转绿、出真实 Release（不改业务代码）；
2. **取得陕西标准官方原文**，替换 `unverified` 种子，避免“假模板”风险；
3. **启动 Phase 1**：标准库 → 工程挂标准 → 结构受控 → 目录语义化；
4. Phase 1 灰度 1 个真实项目后再启动 Phase 2；
5. 每阶段结束必须产出：迁移 + 测试 + 真实 E2E + 发布 artifact + 文档更新。

---

**v1.6.0 负责“可靠的技术、商业化与生产治理底座”；v2.0 负责“真正符合建筑工程规律的资料全生命周期能力”。本轮的价值不是写了多少文档，而是确认了：先把工程、标准和计划做对，资料才会自己长出来。**
