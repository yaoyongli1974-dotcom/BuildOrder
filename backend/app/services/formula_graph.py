"""公式依赖图、失效传播与增量计算（基于 v1.2 受控 Parser/AST/Decimal）。

设计约束：
- 不重新实现解析器，只复用 ``formula_service`` 的编译与全量计算能力；
- 全量计算结果始终是 Oracle；增量结果必须可被全量结果逐项验证；
- 缓存必须绑定模板版本、公式定义、表格尺寸与规则上下文，禁止跨版本复用；
- 依赖图包含区域引用展开后的全部单元格依赖，行列变化时上下文必然变化。
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict, deque
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.services.formula_service import (
    Calculator, CompiledFormula, FormulaError, _cell_raw, _cycle_errors, _range_refs,
    compile_formulas, evaluate_formulas, format_decimal,
)

ENGINE_VERSION = "1.3.0"


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def formula_context(
    template_version_id: str,
    formulas: dict[str, str],
    rows: int,
    cols: int,
    rules_context: Any = None,
) -> str:
    """计算上下文身份：任一输入变化都会改变 hash，旧缓存自动失效。"""
    payload = {
        "engine": ENGINE_VERSION,
        "template_version_id": template_version_id or "",
        "formulas": {str(k).upper(): str(v) for k, v in sorted((formulas or {}).items())},
        "rows": int(rows),
        "cols": int(cols),
        "rules": rules_context if rules_context is not None else {},
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass
class DependencyGraph:
    dependencies: dict[str, set[str]] = field(default_factory=dict)
    dependents: dict[str, set[str]] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    cycle_refs: set[str] = field(default_factory=set)

    def affected_by(self, dirty_refs: set[str]) -> set[str]:
        """返回所有受输入变化影响的公式节点（含直接与传递依赖）。"""
        seen: set[str] = set()
        queue = deque(sorted(dirty_refs))
        while queue:
            ref = queue.popleft()
            for dependent in sorted(self.dependents.get(ref, ())):
                if dependent not in seen:
                    seen.add(dependent)
                    queue.append(dependent)
        return seen


def build_dependency_graph(compiled: dict[str, CompiledFormula]) -> DependencyGraph:
    graph = DependencyGraph()
    cycle_errors = _cycle_errors(compiled)
    graph.cycle_refs = set(cycle_errors)
    dependents: dict[str, set[str]] = defaultdict(set)
    for ref, item in compiled.items():
        deps: set[str] = set()
        for dep in item.refs:
            deps.add(dep)
        for start, end in item.ranges:
            deps.update(_range_refs(start, end))
        graph.dependencies[ref] = deps
        for dep in deps:
            dependents[dep].add(ref)

    # Kahn 拓扑排序；循环节点不进入可计算顺序，由循环错误统一阻断。
    indegree = {ref: 0 for ref in compiled if ref not in graph.cycle_refs}
    edges: dict[str, set[str]] = defaultdict(set)
    for ref in indegree:
        for dep in graph.dependencies.get(ref, ()):
            if dep in indegree and dep != ref:
                edges[dep].add(ref)
                indegree[ref] += 1
            elif dep == ref:
                graph.cycle_refs.add(ref)
    queue = deque(sorted(ref for ref, degree in indegree.items() if degree == 0))
    order: list[str] = []
    while queue:
        ref = queue.popleft()
        order.append(ref)
        for nxt in sorted(edges.get(ref, ())):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
    graph.order = order
    graph.dependents = {key: set(value) for key, value in dependents.items()}
    return graph


def changed_cell_refs(old_cells: dict | None, new_cells: dict | None) -> set[str]:
    """仅比较单元格显示值；样式变化不影响公式结果。"""
    old = old_cells or {}
    new = new_cells or {}
    dirty: set[str] = set()
    for ref in set(old) | set(new):
        if _cell_raw(old, ref) != _cell_raw(new, ref):
            dirty.add(str(ref).upper())
    return dirty


def evaluate_formulas_incremental(
    cells: dict,
    formulas: dict[str, str],
    rows: int,
    cols: int,
    *,
    previous_results: dict[str, str] | None = None,
    previous_errors: dict[str, dict] | None = None,
    previous_context: str | None = None,
    template_version_id: str = "",
    rules_context: Any = None,
    dirty_refs: set[str] | None = None,
    force_full: bool = False,
) -> tuple[dict[str, str], dict[str, dict], dict]:
    """增量计算；结果与 ``evaluate_formulas`` 全量 Oracle 保持一致。

    返回 ``(results, errors, stats)``。stats 含模式、上下文、受影响/计算/复用数量。
    """
    context = formula_context(template_version_id, formulas, rows, cols, rules_context)
    compiled, compile_errors = compile_formulas(formulas, rows, cols)
    cycles = _cycle_errors(compiled)
    structural = {**compile_errors, **cycles}
    stats: dict = {
        "mode": "full",
        "context": context,
        "engine": ENGINE_VERSION,
        "affected": 0,
        "computed": 0,
        "reused": 0,
        "changed_cells": 0,
    }
    if (
        force_full
        or not previous_context
        or previous_context != context
        or previous_results is None
        or previous_errors is None
    ):
        results, errors = evaluate_formulas(cells, formulas, rows, cols)
        stats.update({
            "computed": len(compiled),
            "reused": 0,
            "affected": len(compiled),
        })
        return results, errors, stats

    graph = build_dependency_graph(compiled)
    dirty = {str(ref).upper() for ref in (dirty_refs or set())}
    stats["changed_cells"] = len(dirty)
    affected = graph.affected_by(dirty)
    # 公式自身被改动（调用方已保证 context 相同，因此这里只处理数据脏区）。
    affected &= set(compiled)
    affected -= graph.cycle_refs
    stats["mode"] = "incremental"
    stats["affected"] = len(affected)
    stats["reused"] = len(compiled) - len(affected) - len(structural)
    if not affected:
        # 无公式受影响：保留全部旧结果，但仍要合并结构性错误。
        results = {ref: value for ref, value in previous_results.items() if ref not in structural}
        errors = {ref: err for ref, err in previous_errors.items() if ref not in structural}
        errors.update(structural)
        for ref in errors:
            results.pop(ref, None)
        return results, errors, stats

    preset_results = {
        ref: value for ref, value in previous_results.items()
        if ref in compiled and ref not in affected and ref not in structural
    }
    preset_errors = {
        ref: err for ref, err in previous_errors.items()
        if ref in compiled and ref not in affected and ref not in structural
    }
    calc = Calculator(
        cells, compiled,
        preset_results=preset_results,
        preset_errors=preset_errors,
        recompute=affected,
    )
    errors: dict[str, dict] = {}
    errors.update(structural)
    errors.update(preset_errors)
    for ref in graph.order:
        if ref not in affected:
            continue
        try:
            value = calc.value(ref)
            if value is None:
                raise FormulaError("FORMULA_EMPTY", "公式结果为空")
        except FormulaError as exc:
            if ref not in errors:
                errors[ref] = calc.errors.get(ref) or {
                    "code": exc.code, "message": exc.message, "ref": ref,
                }
    results = dict(preset_results)
    results.update(calc.results)
    # 依赖失败传播：任何引用失败节点的公式都不得保留结果。
    changed = True
    while changed:
        changed = False
        for ref, item in compiled.items():
            if ref in errors:
                results.pop(ref, None)
                continue
            if any(dep in errors for dep in graph.dependencies.get(ref, ())):
                errors[ref] = {
                    "code": "DEPENDENCY_ERROR",
                    "message": f"依赖的公式计算失败: {ref}",
                    "ref": ref,
                }
                results.pop(ref, None)
                changed = True
    for ref in errors:
        results.pop(ref, None)
    stats["computed"] = len(calc.results)
    stats["reused"] = len(preset_results)
    return results, errors, stats


def oracle_diff(
    cells: dict,
    formulas: dict[str, str],
    rows: int,
    cols: int,
    incremental_results: dict[str, str],
    incremental_errors: dict[str, dict],
) -> list[dict]:
    """差分测试辅助：返回增量与全量结果/错误的不一致项。"""
    full_results, full_errors = evaluate_formulas(cells, formulas, rows, cols)
    diffs: list[dict] = []
    for ref in sorted(set(full_results) | set(incremental_results)):
        if full_results.get(ref) != incremental_results.get(ref):
            diffs.append({
                "ref": ref, "kind": "result",
                "oracle": full_results.get(ref), "actual": incremental_results.get(ref),
            })
    for ref in sorted(set(full_errors) | set(incremental_errors)):
        oracle = full_errors.get(ref)
        actual = incremental_errors.get(ref)
        if (oracle or {}).get("code") != (actual or {}).get("code"):
            diffs.append({
                "ref": ref, "kind": "error",
                "oracle": (oracle or {}).get("code"),
                "actual": (actual or {}).get("code"),
            })
    return diffs


def decimal_text(value: Decimal) -> str:
    return format_decimal(value)
