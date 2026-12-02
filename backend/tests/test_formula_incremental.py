"""v1.3 公式依赖图、增量计算与全量 Oracle 差分测试。"""
import random

from app.services.formula_graph import (
    build_dependency_graph,
    changed_cell_refs,
    evaluate_formulas_incremental,
    formula_context,
    oracle_diff,
)
from app.services.formula_service import compile_formulas, evaluate_formulas


def _run_incremental_chain(cells, formulas, rows=20, cols=10, updates=20):
    results, errors, stats = evaluate_formulas_incremental(cells, formulas, rows, cols)
    assert stats["mode"] == "full"
    context = stats["context"]
    for index in range(updates):
        ref = random.choice([f"{chr(65 + random.randrange(5))}{random.randrange(1, 8)}"
                             for _ in range(1)])
        cells[ref] = str(random.randrange(0, 50))
        dirty = changed_cell_refs({}, {ref: cells[ref]})
        results, errors, stats = evaluate_formulas_incremental(
            cells, formulas, rows, cols,
            previous_results=results, previous_errors=errors,
            previous_context=context, dirty_refs=dirty,
        )
        context = stats["context"]
        assert oracle_diff(cells, formulas, rows, cols, results, errors) == [], (
            f"iteration {index} diverged")
    return results, errors


def test_dependency_graph_topology_and_ranges():
    formulas = {"C1": "=A1+A2", "C2": "=C1*B1", "C3": "=SUM(A1:A3)", "C4": "=C2+C3"}
    compiled, errors = compile_formulas(formulas, 20, 10)
    assert not errors
    graph = build_dependency_graph(compiled)
    assert set(graph.dependencies["C3"]) == {"A1", "A2", "A3"}
    assert graph.order.index("C1") < graph.order.index("C2") < graph.order.index("C4")
    assert graph.affected_by({"A1"}) == {"C1", "C2", "C3", "C4"}
    assert graph.affected_by({"B1"}) == {"C2", "C4"}


def test_incremental_matches_full_oracle_for_random_scenarios():
    random.seed(20261201)
    for _ in range(30):
        formulas = {}
        for row in range(1, 8):
            target = f"D{row}"
            left = f"A{row}"
            right = f"B{row}"
            choice = random.randrange(4)
            if choice == 0:
                formulas[target] = f"={left}+{right}"
            elif choice == 1:
                formulas[target] = f"={left}*2-{right}"
            elif choice == 2:
                formulas[target] = f"=SUM(A1:B{row})"
            else:
                formulas[target] = f"=ROUND({left}/3,2)"
        for row in range(1, 6):
            formulas[f"E{row}"] = f"=D{row}+D{row + 1}"
        cells = {}
        for col in "ABCD":
            for row in range(1, 10):
                cells[f"{col}{row}"] = str(random.randrange(0, 20))
        _run_incremental_chain(cells, formulas, updates=15)


def test_incremental_propagates_errors_and_recovers():
    formulas = {"C1": "=A1/B1", "C2": "=C1+1", "C3": "=C2*2"}
    cells = {"A1": "10", "B1": "2"}
    results, errors, stats = evaluate_formulas_incremental(cells, formulas, 10, 10)
    assert results == {"C1": "5", "C2": "6", "C3": "12"}
    context = stats["context"]
    cells["B1"] = "0"
    results, errors, stats = evaluate_formulas_incremental(
        cells, formulas, 10, 10, previous_results=results, previous_errors=errors,
        previous_context=context, dirty_refs={"B1"})
    assert errors["C1"]["code"] == "FORMULA_DIV_ZERO"
    assert errors["C2"]["code"] == "DEPENDENCY_ERROR"
    assert errors["C3"]["code"] == "DEPENDENCY_ERROR"
    assert results == {}
    assert oracle_diff(cells, formulas, 10, 10, results, errors) == []
    # 修复输入后必须恢复，且不能沿用旧错误缓存。
    cells["B1"] = "4"
    results, errors, stats = evaluate_formulas_incremental(
        cells, formulas, 10, 10, previous_results=results, previous_errors=errors,
        previous_context=stats["context"], dirty_refs={"B1"})
    assert results == {"C1": "2.5", "C2": "3.5", "C3": "7"}, results
    assert errors == {}


def test_context_change_forces_full_recalculation_and_cache_is_not_cross_version():
    formulas = {"C1": "=A1+1"}
    cells = {"A1": "1"}
    results, errors, stats = evaluate_formulas_incremental(
        cells, formulas, 10, 10, template_version_id="ver-a")
    assert stats["mode"] == "full"
    results2, errors2, stats2 = evaluate_formulas_incremental(
        cells, formulas, 10, 10, template_version_id="ver-b",
        previous_results=results, previous_errors=errors,
        previous_context=stats["context"], dirty_refs=set())
    assert stats2["mode"] == "full"
    assert results2 == results
    assert formula_context("ver-a", formulas, 10, 10) != formula_context(
        "ver-b", formulas, 10, 10)


def test_incremental_cycle_detection_is_stable():
    formulas = {"C1": "=C2+1", "C2": "=C1+1", "C3": "=C1+2"}
    cells = {}
    results, errors, stats = evaluate_formulas_incremental(cells, formulas, 10, 10)
    assert "C1" in errors and errors["C1"]["code"] == "FORMULA_CIRCULAR"
    assert "C2" in errors
    cells["A1"] = "1"
    results2, errors2, stats2 = evaluate_formulas_incremental(
        cells, formulas, 10, 10, previous_results=results, previous_errors=errors,
        previous_context=stats["context"], dirty_refs={"A1"})
    assert results2 == {}
    assert errors2["C1"]["code"] == "FORMULA_CIRCULAR"
    assert oracle_diff(cells, formulas, 10, 10, results2, errors2) == []
