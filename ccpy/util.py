"""Helpers: números (estilo JS), expressões de $if, $math seguro, $numberSeparator."""
import ast
import math
import random
import re


class ReturnSignal(Exception):
    """$return dentro de uma função do usuário ($function)."""

    def __init__(self, value=""):
        super().__init__(value)
        self.value = value


class Stop(Exception):
    """$stop / $onlyIf falso: aborta a execução e envia `message`."""

    def __init__(self, message=""):
        super().__init__(message)
        self.message = message


NUM_RE = re.compile(r"^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$")


def is_number(s):
    return bool(NUM_RE.match(s or ""))


def num(s):
    """String -> float, como Number() do JS: '' -> 0, lixo -> NaN."""
    if isinstance(s, (int, float)):
        return float(s)
    s = (s or "").strip()
    if s == "":
        return 0.0
    return float(s) if NUM_RE.match(s) else float("nan")


def fmt(x):
    """float -> string como o JS: 1100.0 -> '1100', 1.1 -> '1.1'."""
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, str):
        return x
    x = float(x)
    if x != x:
        return "NaN"
    if x in (math.inf, -math.inf):
        return "Infinity" if x > 0 else "-Infinity"
    if x.is_integer() and abs(x) < 1e21:
        return str(int(x))
    return repr(x)


def js_round(x):
    if x != x or x in (math.inf, -math.inf):
        return x
    return math.floor(x + 0.5)


def number_separator(s, sep=","):
    s = (s or "").strip()
    if not is_number(s):
        return s
    t = fmt(float(s))
    neg = t.startswith("-")
    ip, dot, fp = t.lstrip("-").partition(".")
    ip = re.sub(r"\B(?=(\d{3})+(?!\d))", lambda m: sep, ip)
    return ("-" if neg else "") + ip + dot + fp


# ---------- $math (expr-eval do CC: ^ = potência) ----------
_FUNCS = {
    "sqrt": math.sqrt, "abs": abs, "min": min, "max": max, "floor": math.floor,
    "ceil": math.ceil, "round": js_round, "pow": pow, "sin": math.sin,
    "cos": math.cos, "tan": math.tan, "log": math.log, "exp": math.exp,
    "trunc": math.trunc, "random": lambda *a: random.random(),
}
_BIN = {
    ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b, ast.Pow: lambda a, b: a ** b,
    ast.Mod: lambda a, b: math.fmod(a, b),
}


def _div(a, b):
    if b == 0:
        return math.nan if a == 0 or a != a else math.copysign(math.inf, a)
    return a / b


def safe_math(expr, names=None):
    expr = re.sub(r"(?<![\w.])0+(\d)", r"\1", expr.strip().replace("^", "**"))
    names = names or {}

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.Name) and n.id in names:
            return num(names[n.id])
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Div):
                return _div(a, b)
            if type(n.op) in _BIN:
                return _BIN[type(n.op)](a, b)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
            return float(_FUNCS[n.func.id](*[ev(x) for x in n.args]))
        raise ValueError("expressão não permitida")

    try:
        return ev(ast.parse(expr, mode="eval"))
    except Exception:
        return math.nan


# ---------- expressões do $if / $onlyIf ----------
_CMP = ("===", "!==", "==", "!=", ">=", "<=", ">", "<")


def _split_top(s, sep):
    parts, depth, i, start = [], 0, 0, 0
    while i < len(s):
        c = s[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and s.startswith(sep, i):
            parts.append(s[start:i])
            i += len(sep)
            start = i
            continue
        i += 1
    parts.append(s[start:])
    return parts


def _closing(s):
    depth = 0
    for i, c in enumerate(s):
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
    return -1


def eval_expr(s):
    s = s.strip()
    ors = _split_top(s, "||")
    if len(ors) > 1:
        return any(eval_expr(p) for p in ors)
    ands = _split_top(s, "&&")
    if len(ands) > 1:
        return all(eval_expr(p) for p in ands)
    if s.startswith("(") and _closing(s) == len(s) - 1:
        return eval_expr(s[1:-1])
    return _atom(s)


def _atom(s):
    for i in range(len(s)):
        op = next((o for o in _CMP if s.startswith(o, i)), None)
        if op:
            left, right = s[:i], s[i + len(op):]
            if op == "===":
                return left == right
            if op == "!==":
                return left != right
            if op == "==":
                return left.strip() == right.strip()
            if op == "!=":
                return left.strip() != right.strip()
            a, b = num(left), num(right)
            if a != a or b != b:
                return False
            return {">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[op]
    return s.strip().lower() == "true"
