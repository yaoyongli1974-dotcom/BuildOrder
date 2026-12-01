"""受控公式引擎：专用词法/语法分析 + Decimal 计算，禁止 eval/exec。

支持：数字、单元格引用、区域、+ - * /、括号、SUM/COUNT/MIN/MAX/AVERAGE/ROUND。
公式存储为 {"C10": "=SUM(C2:C9)"}，文档级可覆盖模板公式。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

MAX_FORMULA_LENGTH = 500
MAX_NODES = 200
MAX_DEPTH = 20
MAX_REFS = 100
MAX_RANGE_CELLS = 2000
MAX_ARGS = 20
MAX_RESULT_LENGTH = 200
FUNCTIONS = {"SUM", "COUNT", "MIN", "MAX", "AVERAGE", "ROUND"}
CELL_RE = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,3})$")
NUMBER_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$")


class FormulaError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------- Lexer ----------
@dataclass
class Token:
    kind: str
    value: str
    pos: int


def tokenize(expr: str) -> list[Token]:
    if not isinstance(expr, str):
        raise FormulaError("FORMULA_INVALID", "公式必须为字符串")
    if expr.startswith("="):
        expr = expr[1:]
    if len(expr) > MAX_FORMULA_LENGTH:
        raise FormulaError("FORMULA_TOO_LONG", f"公式长度超过 {MAX_FORMULA_LENGTH} 字符")
    tokens: list[Token] = []
    i = 0
    while i < len(expr):
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isdigit() or (ch == "." and i + 1 < len(expr) and expr[i + 1].isdigit()):
            start = i
            seen_dot = False
            while i < len(expr) and (expr[i].isdigit() or (expr[i] == "." and not seen_dot)):
                if expr[i] == ".":
                    seen_dot = True
                i += 1
            tokens.append(Token("NUMBER", expr[start:i], start))
            continue
        if ch.isalpha():
            start = i
            while i < len(expr) and (expr[i].isalnum() or expr[i] == "_"):
                i += 1
            word = expr[start:i]
            if CELL_RE.fullmatch(word.upper()):
                tokens.append(Token("CELL", word.upper(), start))
            elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", word):
                tokens.append(Token("IDENT", word.upper(), start))
            else:
                raise FormulaError("FORMULA_INVALID", f"非法标识符 {word!r}")
            continue
        if ch in "+-*/(),:":
            tokens.append(Token(ch, ch, i))
            i += 1
            continue
        raise FormulaError("FORMULA_INVALID", f"非法字符 {ch!r}（位置 {i + 1}）")
    tokens.append(Token("EOF", "", len(expr)))
    return tokens


# ---------- AST ----------
@dataclass
class NumberNode:
    value: Decimal


@dataclass
class CellNode:
    ref: str


@dataclass
class RangeNode:
    start: str
    end: str


@dataclass
class UnaryNode:
    op: str
    operand: Any


@dataclass
class BinaryNode:
    op: str
    left: Any
    right: Any


@dataclass
class FunctionNode:
    name: str
    args: list[Any]


class Parser:
    def __init__(self, expr: str):
        self.tokens = tokenize(expr)
        self.index = 0
        self.nodes = 0
        self.depth = 0
        self.refs: list[str] = []
        self.in_function = 0

    def peek(self) -> Token:
        return self.tokens[self.index]

    def take(self, kind: str | None = None) -> Token:
        token = self.peek()
        if kind and token.kind != kind:
            raise FormulaError("FORMULA_INVALID", f"期望 {kind}，实际 {token.value or '结束'}")
        self.index += 1
        return token

    def node(self):
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise FormulaError("FORMULA_TOO_COMPLEX", f"公式节点数超过 {MAX_NODES}")

    def enter(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FormulaError("FORMULA_TOO_DEEP", f"公式嵌套超过 {MAX_DEPTH} 层")

    def leave(self):
        self.depth -= 1

    def parse(self):
        self.enter()
        expr = self.parse_expr()
        self.leave()
        if self.peek().kind != "EOF":
            raise FormulaError("FORMULA_INVALID", f"多余内容 {self.peek().value!r}")
        return expr

    def parse_expr(self):
        self.node()
        left = self.parse_term()
        while self.peek().kind in {"+", "-"}:
            op = self.take().kind
            self.node()
            left = BinaryNode(op, left, self.parse_term())
        return left

    def parse_term(self):
        self.node()
        left = self.parse_unary()
        while self.peek().kind in {"*", "/"}:
            op = self.take().kind
            self.node()
            left = BinaryNode(op, left, self.parse_unary())
        return left

    def parse_unary(self):
        if self.peek().kind in {"+", "-"}:
            self.node()
            op = self.take().kind
            return UnaryNode(op, self.parse_unary())
        return self.parse_primary()

    def parse_primary(self):
        token = self.peek()
        if token.kind == "NUMBER":
            self.node()
            self.take()
            try:
                return NumberNode(Decimal(token.value))
            except InvalidOperation:
                raise FormulaError("FORMULA_INVALID", f"非法数字 {token.value}")
        if token.kind == "CELL":
            self.node()
            self.take()
            if self.peek().kind == ":":
                if not self.in_function:
                    raise FormulaError("FORMULA_INVALID", "区域引用只能出现在函数参数中")
                self.take(":")
                end = self.take("CELL")
                self.refs.extend([token.value, end.value])
                return RangeNode(token.value, end.value)
            self.refs.append(token.value)
            return CellNode(token.value)
        if token.kind == "IDENT":
            self.node()
            name = self.take().value
            if name not in FUNCTIONS:
                raise FormulaError("FORMULA_UNKNOWN_FUNCTION", f"不支持的函数 {name}")
            self.take("(")
            args = []
            self.in_function += 1
            try:
                if self.peek().kind != ")":
                    while True:
                        if len(args) >= MAX_ARGS:
                            raise FormulaError("FORMULA_TOO_COMPLEX", f"函数参数超过 {MAX_ARGS} 个")
                        self.enter()
                        args.append(self.parse_expr())
                        self.leave()
                        if self.peek().kind != ",":
                            break
                        self.take(",")
            finally:
                self.in_function -= 1
            self.take(")")
            if name == "ROUND" and len(args) != 2:
                raise FormulaError("FORMULA_INVALID", "ROUND 需要 2 个参数")
            if name != "ROUND" and not args:
                raise FormulaError("FORMULA_INVALID", f"{name} 至少需要 1 个参数")
            return FunctionNode(name, args)
        if token.kind == "(":
            self.take("(")
            self.enter()
            inner = self.parse_expr()
            self.leave()
            self.take(")")
            return inner
        raise FormulaError("FORMULA_INVALID", f"无法解析的位置 {token.pos + 1}")


# ---------- compilation ----------
@dataclass
class CompiledFormula:
    ref: str
    expression: str
    ast: Any
    refs: set[str]
    ranges: list[tuple[str, str]]


def ref_to_rc(ref: str) -> tuple[int, int] | None:
    m = CELL_RE.fullmatch(str(ref).upper())
    if not m:
        return None
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return int(m.group(2)) - 1, col - 1


def rc_to_ref(row: int, col: int) -> str:
    label = ""
    n = col + 1
    while n:
        n, rem = divmod(n - 1, 26)
        label = chr(65 + rem) + label
    return f"{label}{row + 1}"


def normalize_formulas(raw: dict | None) -> dict[str, str]:
    result: dict[str, str] = {}
    if not raw:
        return result
    if not isinstance(raw, dict):
        raise FormulaError("FORMULA_INVALID", "formulas 必须为对象")
    for key, value in raw.items():
        ref = str(key).upper()
        if not CELL_RE.fullmatch(ref):
            raise FormulaError("FORMULA_INVALID", f"公式目标单元格无效: {key}")
        expr = value.get("expression") if isinstance(value, dict) else value
        if not isinstance(expr, str) or not expr.strip():
            raise FormulaError("FORMULA_INVALID", f"单元格 {ref} 的公式为空")
        result[ref] = expr if expr.startswith("=") else f"={expr}"
    return result


def compile_formula(ref: str, expression: str) -> CompiledFormula:
    parser = Parser(expression)
    ast = parser.parse()
    ranges = []
    for node in _walk(ast):
        if isinstance(node, RangeNode):
            ranges.append((node.start, node.end))
    if len(parser.refs) > MAX_REFS:
        raise FormulaError("FORMULA_TOO_COMPLEX", f"引用数量超过 {MAX_REFS}")
    return CompiledFormula(ref, expression, ast, set(parser.refs), ranges)


def _walk(node):
    yield node
    if isinstance(node, UnaryNode):
        yield from _walk(node.operand)
    elif isinstance(node, BinaryNode):
        yield from _walk(node.left)
        yield from _walk(node.right)
    elif isinstance(node, FunctionNode):
        for arg in node.args:
            yield from _walk(arg)


def compile_formulas(formulas: dict[str, str], rows: int, cols: int) -> tuple[dict[str, CompiledFormula], dict[str, dict]]:
    compiled: dict[str, CompiledFormula] = {}
    errors: dict[str, dict] = {}
    for ref, expr in formulas.items():
        try:
            pos = ref_to_rc(ref)
            if pos is None or not (0 <= pos[0] < rows and 0 <= pos[1] < cols):
                raise FormulaError("FORMULA_REF_OUT_OF_RANGE", f"公式目标 {ref} 超出表格范围")
            item = compile_formula(ref, expr)
            for dep in item.refs:
                p = ref_to_rc(dep)
                if p is None or not (0 <= p[0] < rows and 0 <= p[1] < cols):
                    raise FormulaError("FORMULA_REF_OUT_OF_RANGE", f"公式引用 {dep} 超出表格范围")
            for start, end in item.ranges:
                a, b = ref_to_rc(start), ref_to_rc(end)
                if not a or not b:
                    raise FormulaError("FORMULA_INVALID", f"区域引用无效 {start}:{end}")
                count = (abs(a[0] - b[0]) + 1) * (abs(a[1] - b[1]) + 1)
                if count > MAX_RANGE_CELLS:
                    raise FormulaError("FORMULA_RANGE_TOO_LARGE", f"区域 {start}:{end} 超过 {MAX_RANGE_CELLS} 格")
                if not (0 <= a[0] < rows and 0 <= a[1] < cols and 0 <= b[0] < rows and 0 <= b[1] < cols):
                    raise FormulaError("FORMULA_REF_OUT_OF_RANGE", f"区域 {start}:{end} 超出表格范围")
            compiled[ref] = item
        except FormulaError as exc:
            errors[ref] = {"code": exc.code, "message": exc.message, "ref": ref}
    return compiled, errors


def _cycle_errors(compiled: dict[str, CompiledFormula]) -> dict[str, dict]:
    errors: dict[str, dict] = {}
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(ref: str):
        if state.get(ref) == 1:
            idx = stack.index(ref) if ref in stack else 0
            for item in stack[idx:]:
                errors[item] = {"code": "FORMULA_CIRCULAR", "message": f"公式存在循环引用: {' → '.join(stack[idx:] + [ref])}", "ref": item}
            return
        if state.get(ref) == 2:
            return
        state[ref] = 1
        stack.append(ref)
        for dep in compiled[ref].refs:
            if dep in compiled:
                visit(dep)
        stack.pop()
        state[ref] = 2

    for ref in compiled:
        if state.get(ref, 0) == 0:
            visit(ref)
    return errors


def _cell_raw(cells: dict, ref: str):
    raw = cells.get(ref, "")
    if isinstance(raw, dict):
        raw = raw.get("value", raw.get("text", ""))
    return "" if raw is None else str(raw).strip()


def _range_refs(start: str, end: str):
    a, b = ref_to_rc(start), ref_to_rc(end)
    return [rc_to_ref(r, c) for r in range(min(a[0], b[0]), max(a[0], b[0]) + 1)
            for c in range(min(a[1], b[1]), max(a[1], b[1]) + 1)]


def _dec(value) -> Decimal | None:
    if isinstance(value, Decimal):
        return value
    text = str(value).strip()
    if text == "":
        return None
    if not NUMBER_RE.fullmatch(text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def format_decimal(value: Decimal) -> str:
    if not value.is_finite():
        raise FormulaError("FORMULA_OVERFLOW", "计算结果不是有限数值")
    if value == 0:
        return "0"
    text = format(value.normalize(), "f")
    if len(text) > MAX_RESULT_LENGTH:
        raise FormulaError("FORMULA_OVERFLOW", f"计算结果超过 {MAX_RESULT_LENGTH} 字符")
    return text


class Calculator:
    def __init__(self, cells: dict, compiled: dict[str, CompiledFormula],
                 preset_results: dict[str, str] | None = None,
                 preset_errors: dict[str, dict] | None = None,
                 recompute: set[str] | None = None):
        self.cells = cells
        self.compiled = compiled
        self.results: dict[str, str] = {}
        self.errors: dict[str, dict] = {}
        self.active: set[str] = set()
        # 增量计算：未受影响节点直接复用旧结果/旧错误，不再求值。
        self.preset_results = preset_results or {}
        self.preset_errors = preset_errors or {}
        self.recompute = recompute

    def value(self, ref: str):
        if ref in self.results:
            return Decimal(self.results[ref])
        if ref in self.compiled:
            if ref in self.active:
                raise FormulaError("FORMULA_CIRCULAR", f"公式循环引用: {ref}")
            if ref in self.preset_errors:
                raise FormulaError("DEPENDENCY_ERROR", f"依赖公式 {ref} 计算失败")
            if (ref in self.preset_results
                    and (self.recompute is None or ref not in self.recompute)):
                return Decimal(self.preset_results[ref])
            if ref in self.errors:
                raise FormulaError("DEPENDENCY_ERROR", f"依赖公式 {ref} 计算失败")
            self.active.add(ref)
            try:
                result = self.eval(self.compiled[ref].ast)
                self.results[ref] = format_decimal(result)
                return result
            except FormulaError as exc:
                dependent = any(dep in self.errors for dep in self.compiled[ref].refs)
                if dependent:
                    self.errors[ref] = {
                        "code": "DEPENDENCY_ERROR",
                        "message": f"依赖的公式计算失败: {ref}",
                        "ref": ref,
                    }
                else:
                    self.errors[ref] = {"code": exc.code, "message": exc.message, "ref": ref}
                raise
            finally:
                self.active.discard(ref)
        raw = _cell_raw(self.cells, ref)
        if raw == "":
            return None
        dec = _dec(raw)
        if dec is not None:
            return dec
        return raw

    def numeric(self, value, ref: str | None = None) -> Decimal:
        if value is None:
            return Decimal(0)
        if isinstance(value, Decimal):
            return value
        raise FormulaError("FORMULA_TYPE_ERROR", f"{ref or '值'} 不是数值，不能参与计算")

    def flatten(self, node):
        if isinstance(node, RangeNode):
            for ref in _range_refs(node.start, node.end):
                yield self.value(ref), ref
        else:
            yield self.eval(node), None

    def eval(self, node):
        if isinstance(node, NumberNode):
            return node.value
        if isinstance(node, CellNode):
            value = self.value(node.ref)
            return self.numeric(value, node.ref) if value is not None else Decimal(0)
        if isinstance(node, UnaryNode):
            val = self.numeric(self.eval(node.operand))
            return -val if node.op == "-" else val
        if isinstance(node, BinaryNode):
            left = self.numeric(self.eval(node.left))
            right = self.numeric(self.eval(node.right))
            if node.op == "+":
                return left + right
            if node.op == "-":
                return left - right
            if node.op == "*":
                return left * right
            if right == 0:
                raise FormulaError("FORMULA_DIV_ZERO", "公式除数为 0")
            return left / right
        if isinstance(node, FunctionNode):
            name = node.name
            if name == "ROUND":
                val = self.numeric(self.eval(node.args[0]))
                digits = self.eval(node.args[1])
                if not isinstance(digits, Decimal) or digits != digits.to_integral_value() or not -10 <= digits <= 10:
                    raise FormulaError("FORMULA_TYPE_ERROR", "ROUND 小数位数必须为 -10..10 的整数")
                quant = Decimal(1).scaleb(-int(digits))
                try:
                    return val.quantize(quant, rounding=ROUND_HALF_UP)
                except InvalidOperation:
                    raise FormulaError("FORMULA_OVERFLOW", "ROUND 精度溢出")
            values = []
            for arg in node.args:
                for value, ref in self.flatten(arg):
                    if value is None or value == "":
                        continue
                    dec = _dec(value)
                    if dec is None:
                        if name == "COUNT":
                            continue
                        raise FormulaError("FORMULA_TYPE_ERROR", f"{ref or '参数'} 不是数值")
                    values.append(dec)
            if name == "COUNT":
                return Decimal(len(values))
            if not values:
                raise FormulaError("FORMULA_EMPTY", f"{name} 没有可计算的非空数值")
            if name == "SUM":
                return sum(values, Decimal(0))
            if name == "MIN":
                return min(values)
            if name == "MAX":
                return max(values)
            if name == "AVERAGE":
                return sum(values, Decimal(0)) / Decimal(len(values))
        raise FormulaError("FORMULA_INVALID", "无法计算的公式节点")


def evaluate_formulas(cells: dict, formulas: dict[str, str], rows: int, cols: int) -> tuple[dict[str, str], dict[str, dict]]:
    compiled, errors = compile_formulas(formulas, rows, cols)
    errors.update(_cycle_errors(compiled))
    calc = Calculator(cells, compiled)
    for ref in compiled:
        if ref in errors:
            continue
        try:
            value = calc.value(ref)
            if value is None:
                raise FormulaError("FORMULA_EMPTY", "公式结果为空")
        except FormulaError as exc:
            if ref not in errors:
                errors[ref] = calc.errors.get(ref) or {
                    "code": exc.code, "message": exc.message, "ref": ref}
    for ref in list(errors):
        calc.results.pop(ref, None)
    # 依赖失败：任何引用了失败公式的公式也标记为失败
    changed = True
    while changed:
        changed = False
        for ref, item in compiled.items():
            if ref in errors:
                continue
            if any(dep in errors for dep in item.refs):
                errors[ref] = {"code": "DEPENDENCY_ERROR", "message": "依赖的公式计算失败", "ref": ref}
                calc.results.pop(ref, None)
                changed = True
    return calc.results, errors


def validate_formulas(formulas: dict, rows: int, cols: int) -> tuple[dict[str, str], list[str]]:
    try:
        normalized = normalize_formulas(formulas)
    except FormulaError as exc:
        return {}, [exc.message]
    _, errors = compile_formulas(normalized, rows, cols)
    errors.update(_cycle_errors(_compile_for_cycle(normalized, rows, cols)))
    return normalized, [item["message"] for item in errors.values()]


def _compile_for_cycle(normalized: dict[str, str], rows: int, cols: int) -> dict[str, CompiledFormula]:
    compiled, _ = compile_formulas(normalized, rows, cols)
    return compiled


def effective_cells(cells: dict, results: dict[str, str]) -> dict:
    merged: dict[str, Any] = {}
    for ref, value in (cells or {}).items():
        merged[ref] = dict(value) if isinstance(value, dict) else {"value": value, "style": {}}
    for ref, value in (results or {}).items():
        if ref in merged:
            merged[ref]["value"] = value
        else:
            merged[ref] = {"value": value, "style": {}}
    return merged


def evaluate_expression(expression: str, cells: dict, rows: int, cols: int) -> Decimal:
    """计算独立表达式（规则/合计校验），不向资料写入公式结果。"""
    anchor = rc_to_ref(0, 0)
    compiled, errors = compile_formulas({anchor: expression}, rows, cols)
    if errors:
        item = next(iter(errors.values()))
        raise FormulaError(item["code"], item["message"])
    calc = Calculator(cells, compiled)
    value = calc.value(anchor)
    if value is None:
        raise FormulaError("FORMULA_EMPTY", "表达式结果为空")
    return value
