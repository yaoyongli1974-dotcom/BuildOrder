"""公式引擎安全与精度单元测试，不依赖 HTTP。"""
from decimal import Decimal

import pytest

from app.services import formula_service
from app.services.formula_service import (
    FormulaError, effective_cells, evaluate_expression, evaluate_formulas,
    validate_formulas,
)


def test_arithmetic_functions_and_decimal_precision():
    cells = {"A1": "0.1", "A2": "0.2", "A3": "3", "A4": "bad"}
    formulas = {
        "B1": "=A1+A2",
        "B2": "=SUM(A1:A3)",
        "B3": "=COUNT(A1:A4)",
        "B4": "=MIN(A1:A3)",
        "B5": "=MAX(A1:A3)",
        "B6": "=AVERAGE(A1:A3)",
        "B7": "=ROUND(A1+A2,2)",
    }
    cells["A0"] = "0"
    results, errors = evaluate_formulas(cells, formulas, 10, 3)
    assert errors == {}
    assert results["B1"] == "0.3"
    assert results["B2"] == "3.3"
    assert results["B3"] == "3"
    assert results["B4"] == "0.1"
    assert results["B5"] == "3"
    assert results["B6"].startswith("1.1")
    assert results["B7"] == "0.3"
    assert effective_cells(cells, results)["B2"]["value"] == "3.3"


def test_type_errors_division_by_zero_and_empty_values():
    cells = {"A1": "文本", "A2": "", "A3": "0"}
    cases = {
        "B1": "=A1+1",
        "B2": "=A3/0",
        "B3": "=SUM(A2:A2)",
        "B4": "=ROUND(A1,2)",
    }
    results, errors = evaluate_formulas(cells, cases, 5, 3)
    assert "B1" in errors and errors["B1"]["code"] == "FORMULA_TYPE_ERROR"
    assert "B2" in errors and errors["B2"]["code"] == "FORMULA_DIV_ZERO"
    assert "B3" in errors and errors["B3"]["code"] == "FORMULA_EMPTY"
    assert "B4" in errors
    assert results == {}
    assert evaluate_expression("=A2+2", cells, 5, 3) == Decimal(2)


def test_cycles_dependency_failures_are_detected():
    formulas = {"A1": "=A2", "A2": "=A3", "A3": "=A1"}
    _, errors = evaluate_formulas({}, formulas, 5, 3)
    assert all(errors[r]["code"] == "FORMULA_CIRCULAR" for r in ("A1", "A2", "A3"))

    formulas = {"A1": "=B1", "B1": "=1/0", "C1": "=A1+1"}
    results, errors = evaluate_formulas({}, formulas, 5, 4)
    assert "B1" in errors and errors["B1"]["code"] == "FORMULA_DIV_ZERO"
    assert "A1" in errors and errors["A1"]["code"] == "DEPENDENCY_ERROR"
    assert "C1" in errors and errors["C1"]["code"] == "DEPENDENCY_ERROR"
    assert results == {}


def test_out_of_range_targets_and_references():
    _, errors = evaluate_formulas({}, {"D1": "=A1"}, 3, 3)
    assert errors["D1"]["code"] == "FORMULA_REF_OUT_OF_RANGE"
    _, errors = evaluate_formulas({}, {"A1": "=D1"}, 3, 3)
    assert errors["A1"]["code"] == "FORMULA_REF_OUT_OF_RANGE"
    _, errors = evaluate_formulas({}, {"A1": "=SUM(A1:D4)"}, 3, 3)
    assert errors["A1"]["code"] in {"FORMULA_REF_OUT_OF_RANGE", "FORMULA_RANGE_TOO_LARGE"}


@pytest.mark.parametrize("expr,code", [
    ("=__import__('os').system('id')", "FORMULA_INVALID"),
    ("=exec('x')", "FORMULA_INVALID"),
    ("=EVAL(1)", "FORMULA_UNKNOWN_FUNCTION"),
    ("=1;DROP TABLE users", "FORMULA_INVALID"),
    ("=1+*2", "FORMULA_INVALID"),
    ("=SUM(A1:A2", "FORMULA_INVALID"),
    ("=ROUND(1)", "FORMULA_INVALID"),
    ("=SUM()", "FORMULA_INVALID"),
])
def test_malicious_and_malformed_expressions_rejected(expr, code):
    _, errors = evaluate_formulas({}, {"C1": expr}, 10, 5)
    assert errors["C1"]["code"] == code, errors


def test_resource_limits_reject_instead_of_hanging():
    long_formula = "=" + "+".join(["1"] * 400)
    _, errors = evaluate_formulas({}, {"A1": long_formula}, 10, 5)
    assert errors["A1"]["code"] in {"FORMULA_INVALID", "FORMULA_TOO_COMPLEX", "FORMULA_TOO_LONG"}

    deep = "=" + "(" * 30 + "1" + ")" * 30
    _, errors = evaluate_formulas({}, {"A1": deep}, 10, 5)
    assert errors["A1"]["code"] == "FORMULA_TOO_DEEP"

    many_args = "=SUM(" + ",".join(["1"] * 30) + ")"
    _, errors = evaluate_formulas({}, {"A1": many_args}, 10, 5)
    assert errors["A1"]["code"] == "FORMULA_TOO_COMPLEX"

    huge_range = "=SUM(A1:Z500)"
    _, errors = evaluate_formulas({}, {"A1": huge_range}, 500, 100)
    assert errors["A1"]["code"] == "FORMULA_RANGE_TOO_LARGE"

    many_refs = "=SUM(" + ",".join([f"A{i}" for i in range(1, 121)]) + ")"
    _, errors = evaluate_formulas({}, {"B1": many_refs}, 200, 5)
    assert errors["B1"]["code"] == "FORMULA_TOO_COMPLEX"


def test_validate_formulas_returns_structure_errors():
    normalized, errors = validate_formulas({"A1": "1+1"}, 5, 5)
    assert normalized == {"A1": "=1+1"} and errors == []
    _, errors = validate_formulas({"A1": "=A2", "A2": "=A1"}, 5, 5)
    assert any("循环" in message or "CIRCULAR" in message for message in errors)
    _, errors = validate_formulas({"Z9": "=1"}, 3, 3)
    assert errors
    with pytest.raises(FormulaError):
        formula_service.normalize_formulas({"1A": "=1"})
