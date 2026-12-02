# 20 · Phase 1 实施记录（标准体系与目录语义，2026-12-03）

> 分支 `phase1/standards-foundation`，基线 `e2e77a2`（Phase 0 已合并入 master）。本文只记录**已落地并可验证**的内容；未完成项单列，不得视为已完成。

## 20.1 本轮交付范围

| 交付 | 状态 | 证据 |
|---|---|---|
| 5 张标准表 + 9 处扩列迁移 | ✅ | `backend/alembic/versions/e1f2a3b4c5d6_v2_0_1_standards.py`，SQLite `upgrade → downgrade → upgrade` 通过 |
| 标准主数据/版本/适用范围服务 | ✅ | `backend/app/services/standard_service.py` |
| 标准包（标准集合）与发布/归档 | ✅ | 同上 `create_set` / `publish_set` |
| 工程挂标准包（显式绑定 + 地区专业回退） | ✅ | `PUT /projects/{id}/standard-binding`、`GET /projects/{id}/standard-set` |
| 结构节点受控类型 + `attributes` | ✅ | `STRUCTURE_NODE_TYPES`、迁移新增列、API/前端 |
| 目录语义字段（必填数量/默认模板/条文引用） | ✅ | `document_categories` 四列 + `catalog_service._flatten` 透传 |
| 标准 API 14 个端点 | ✅ | `backend/app/api/standards.py` |
| 后端测试 | ✅ 8 项新增，全量 201 passed / 12 skipped | `backend/tests/test_v2_standards.py` |
| 种子数据（陕西骨架） | ✅ 幂等 | `scripts/seed_standard_package.py`（默认 `unverified` + 草稿） |
| 前端“标准规范”页（标准 + 标准包） | ✅ 列表/新建/版本/发布/详情 | `frontend/src/pages/Standards.tsx` |
| 工程标准绑定卡片 | ✅ | `frontend/src/components/ProjectStandardCard.tsx` |
| 结构页受控类型 + JSON 属性编辑 | ✅ | `frontend/src/pages/StructureManage.tsx` |
| 前端 typecheck / lint / 单测 | ✅ 97 passed | `npm run typecheck`、`eslint`、`npm run test` |

## 20.2 关键设计落地

1. **不建 `ConstructionLocation`**：部位与分部分项共用 `project_structure_nodes`，`node_type` 受控为
   `unit/branch/subbranch/subitem/inspection/building/floor/zone/part`，历史值（`subpart/batch/other`）只渲染不迁移。
2. **标准 ≠ 条文库**：`standards/standard_versions` 是主数据；既有 `standard_clauses` 仍只服务 AI 引用，两者不合并。
3. **标准包版本不可变、同 code 仅一个 published**：`publish_set` 会把同 code 旧版置 `archived`，与模板/目录发布语义一致。
4. **工程绑定优先级**：显式 `standard_set_id` > 按 `region_code + professional_category` 匹配最新 published > 无。
5. **目录语义向后兼容**：旧目录模板 `items` 无 `required_qty` 等键时落库为 `NULL`/空数组，**不产生计划语义**；只有显式写了 `required_qty` 的节点才具备“应做数量”。
6. **不伪造合规内容**：种子只写标准引用与说明，`verification_state=unverified`，不生成任何目录节点或资料表格；DB61/T 5057-2023 因无法确认而未写入。

## 20.3 已知未完成（不得宣称 Phase 1 全部完成）

| 项 | 说明 |
|---|---|
| 陕西目录包 60–120 节点 | 需先取得 DB 61/T 5121-2025 官方原文，逐条映射；当前仅有标准包骨架 |
| 标准—模板关联的实际填充 | `templates.standard_id` 字段已具备，尚未在模板导入/编辑流程中强制填写 |
| 标准变更影响分析 | 设计已定（文档 14），未实现影响扫描服务 |
| 前端页面测试 | 新增页面暂无 vitest 用例；后端逻辑已覆盖 |
| 施工工序与资料计划 | 属 Phase 2，本轮未开始 |
| 真实地区标准核验 | 仍为 NOT_VERIFIED（无官方原文） |

## 20.4 验收对照（Phase 1 出口）

| 验收标准 | 结果 |
|---|---|
| 新迁移可 upgrade/downgrade 往返 | ✅ |
| 旧数据不受影响（仅加列/加表） | ✅ 无删列/改类型 |
| 标准编码唯一、标准包 (code,version) 唯一 | ✅ 数据库约束 + 测试 |
| 未发布标准包不可被工程绑定 | ✅ 422 `STANDARD_SET_NOT_PUBLISHED` |
| 非管理员不可维护标准 | ✅ 403 `ADMIN_REQUIRED` |
| 非项目成员不可绑定标准 | ✅ 403/404 |
| 历史结构节点仍可读写 | ✅ `node_type` 不校验枚举、`attributes` 默认 `{}` |
| 旧目录模板应用行为不变 | ✅ 测试覆盖 `required_qty is None` |
| 全量后端测试通过 | ✅ 201 passed |
| 前端 typecheck/lint/单测通过 | ✅ 97 passed |

## 后续补全（见 21-phase1-catalog-package.md）

- 已补：陕西房建目录包骨架 `CT-SN-FJ-2025`（114 节点）、目录发布强制关联标准（地区目录）、目录模板地区/专业/标准 API 与前端表单。
- 已补：`backend/tests/test_v2_catalog_package.py`（6 用例）；全量后端 207 passed / 12 skipped。
- 仍缺：全分部分项铺开、模板绑定、条文关联、标准原文核验、标准变更影响分析、模板—标准强制关联。
