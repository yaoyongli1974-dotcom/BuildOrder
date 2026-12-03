# 15 · AI 融合设计

> 定位：**AI 是业务辅助，不是工程事实的来源。**
> 复用：`ai_model_adapters.py`（LocalRulesProvider / HttpModelProvider / 熔断 / 限流）、`ai_billing_service`（预算/成本/request_id 幂等）、`ai_service`（suggest/decide/check_document/list_clauses）。

## 15.1 八类 AI 能力与边界

| # | 能力 | 输入 | 输出 | 风险 | 阶段 |
|---|---|---|---|---|---|
| 1 | 按工程类型推荐资料目录 | 工程类型/地区/专业 | **建议**目录项清单（带依据） | 推荐偏差 | P6（P1 可用规则版） |
| 2 | 按工序推荐资料任务 | 工序/部位/专业 | 建议规则命中 | 漏项/多项 | P6 |
| 3 | 推荐适用模板 | 资料名称/类别/标准 | 候选模板 + 匹配理由 | 版本错误 | P3（规则优先） |
| 4 | 识别资料缺项 | 计划项 + 已有资料 | 缺项清单 + 原因 | 误报/漏报 | P3 |
| 5 | 检查内容冲突 | 资料字段 + 关联资料 | 冲突点 + 建议核对项 | 误判 | P3 |
| 6 | 辅助理解规范条文 | 条文编号/问题 | 解释 + 原文引用 | 幻觉 | P6 |
| 7 | 辅助填充有来源信息 | 工程/结构/标准数据 | 建议值 + 来源键 | **伪造事实** | P3（严格白名单） |
| 8 | 辅助分类与组卷 | 已通过资料清单 | 建议卷结构 | 归档错误 | P5/P6 |

## 15.2 输出分级（UI 必须标注）

| 级别 | 标识 | 含义 | 是否可直接采纳 |
|---|---|---|---|
| **事实** | 蓝色“数据” | 来自数据库/标准原文，附来源键 | 是（只读） |
| **规则推导** | 灰色“规则” | 引擎按规则计算（如缺项、冲突） | 是（可复核） |
| **AI 建议** | 紫色“建议” | 模型输出 | **否，需人工确认** |
| **待人工确认** | 黄色“待确认” | 存在歧义或低置信 | 否 |

数据结构：

```json
{
  "kind": "ai_suggestion",
  "confidence": 0.72,
  "value": "建议补做「钢筋连接复试报告」",
  "rationale": "工序 STR-REBAR-COLUMN 的规则要求 test_report，当前无关联",
  "sources": [{"type": "rule", "ref": "RULE-REBAR-002"},
              {"type": "standard", "ref": "DB 61/T 5121-2025 5.3.2", "verification": "partial"}],
  "requires_confirmation": true
}
```

## 15.3 绝对禁止（红线）

| 禁止 | 原因 |
|---|---|
| 生成/推测施工日期、检测数值、验收结论、签名、签章 | 工程事实与法律责任 |
| 用 AI 输出替换标准原文 | 幻觉风险 |
| 将 AI 建议自动写入资料并提交审核 | 责任不可追溯 |
| 把 `partial`/`unverified` 标准作为“合规依据” | 误导 |
| 将用户资料内容发送到未签约的第三方模型 | 数据合规 |

技术约束：所有 AI 写操作必须经过 `ai_service.decide`（人工采纳）落库，且记录 `ai_call_id`、`prompt_version`、`model`、`confidence`。

## 15.4 架构

```mermaid
flowchart LR
  UI[前端 AI 面板] --> API[/api/v1/ai/*/]
  API --> S[ai_service]
  S --> B[ai_billing_service.reserve_call]
  S --> P[ai_model_adapters: LocalRules / Http]
  P -->|usage/request_id| S
  S --> B2[settle_success / release_call / mark_unknown]
  S --> DB[(ai_calls / ai_suggestions / ai_budgets)]
  S --> G[Guardrails: 白名单字段 / 禁用字段 / 引用校验]
```

**本地优先**：可规则化的能力（缺项、冲突、模板匹配）先用 `LocalRulesProvider`，不调用外部模型；外部模型仅用于“条文解释/自然语言建议”。

## 15.5 每个能力的实现要点

### 15.5.1 缺项识别（规则优先，模型兜底）

```python
candidates = completeness_service.gaps(project_id)   # 确定性
if candidates:
    return rule_output(candidates)                    # kind=rule
# 模型只做“解释与优先级排序”，不新增缺项
ranked = llm.rank(candidates)
```

### 15.5.2 内容冲突检查

复用 `quality_service` 的 `basic_info_conflict`/`date_logic`/`relation_missing` 规则，AI 只补充“语义冲突”（如描述与结论矛盾），输出必须给出行号/单元格定位。

### 15.5.3 字段填充白名单

| 允许 | 来源 |
|---|---|
| 工程名称、编号、五方单位、地址、项目经理 | `projects.*` |
| 单位工程、部位路径 | `project_structure_nodes.path` |
| 工序名称、计划日期（标注“计划”） | `construction_processes.*` |
| 标准编号、条文号 | `standard_versions`/`standard_clauses` |

| 禁止 | 说明 |
|---|---|
| 检查日期、施工日期、检测值、结论、签名 | 必须人工填 |

### 15.5.4 条文解释

- 必须引用 `standard_clauses` 中的原文（现有表），无原文则回答“库内无该条文，建议查阅原文”；
- 输出附 `source_url` 与 `verification_state`；
- 禁止编造条款号。

## 15.6 成本与预算（复用 v1.6.0）

| 机制 | 现状 | v2 用法 |
|---|---|---|
| `AiPriceVersion` | 已有 | 按 provider/model 计价 |
| `AiBudget`（日/月/用户/组织） | 已有 | 计划生成建议、批量缺项解释可能产生大量调用，需设上限 |
| `reserve_call` → `settle_success`/`release_call`/`mark_unknown` | 已有 | 全部 AI 端点必须走此链路 |
| `request_id` 幂等 | 已有 | 前端重试不重复计费 |
| `usage_summary` | 已有 | 运营看板 |

**批量场景限流**：一次“全项目缺项解释”最多 N 条（默认 50），超出走规则结果不调模型。

## 15.7 评测与质量门禁

| 指标 | 方法 | 门槛 |
|---|---|---|
| 缺项召回 | 人工标注 50 个工程样本 | ≥95%（规则部分） |
| 冲突误报率 | 同上 | ≤10% |
| 条文引用准确率 | 抽样 100 条 | 100% 可追溯到库内原文 |
| 事实字段误填 | 审计 AI 写入 | **0**（白名单机制保证） |

新增测试：`test_v2_ai_guardrails.py`（禁止字段不可写、无来源不输出、预算超限拒绝）。

## 15.8 API（P6）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/projects/{id}/ai/plan-suggestions` | 目录/计划建议（rule 优先） |
| POST | `/api/v1/documents/{id}/ai/conflict-check` | 语义冲突检查 |
| POST | `/api/v1/ai/clause-explain` | 条文解释（必须带 clause_id） |
| POST | `/api/v1/ai/suggestions/{id}:accept` | 人工采纳（写审计） |
| POST | `/api/v1/ai/suggestions/{id}:reject` | 拒绝（记录原因） |

现有 `/ai/*` 端点保持不变，新端点独立。

## 15.9 与 v1.6.0 的关系

- **复用**：适配器、预算、计费、审计、`ai_suggestions` 表；
- **扩展**：`ai_suggestions` 增加 `scope`（document/plan/completeness/clause）、`sources jsonb`、`confidence`；
- **不改**：`mark_unknown` 语义、`request_id` 幂等、预算 fail-closed。

**结论：AI 不是 v2.0 的第一优先级；先把规则与数据结构做对，AI 才有可靠的输入。**
