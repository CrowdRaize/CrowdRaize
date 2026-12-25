"""JSONLogic allow-list, static safety checks, and deterministic evaluator (POC-F01, POC-F06)."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from poc_spec.errors import SpecError

MAX_EVAL_OPS = 1000


class EngineError(Exception):
    """Raised when JSONLogic or flow evaluation fails."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


@dataclass
class OpBudget:
    remaining: int = MAX_EVAL_OPS

    def consume(self, count: int = 1) -> None:
        self.remaining -= count
        if self.remaining < 0:
            raise EngineError("op_budget_exceeded", "Expression evaluation exceeded operation budget.")


ALLOWED_OPERATORS: frozenset[str] = frozenset(
    {
        "var",
        "missing",
        "if",
        "==",
        "===",
        "!=",
        "!==",
        "!",
        "!!",
        "or",
        "and",
        ">",
        ">=",
        "<",
        "<=",
        "max",
        "min",
        "+",
        "-",
        "*",
        "/",
        "%",
        "in",
        "cat",
        "substr",
    }
)

ALLOWED_VAR_PREFIXES: tuple[str, ...] = (
    "inputs.",
    "context.",
    "persona.",
    "vars.",
    "record.",
)

MAX_DEPTH = 6
MAX_NODES = 40

_VAR_PATH_RE = re.compile(r"^(inputs|context|persona|vars|record)\.[a-zA-Z0-9_]+(\.[a-zA-Z0-9_]+)*$")


def _check_var_path(value: Any, path: str, errors: list[SpecError]) -> None:
    if not isinstance(value, str) or not _VAR_PATH_RE.match(value):
        errors.append(
            SpecError(
                code="safety_jsonlogic",
                path=path,
                message="JSONLogic var path must start with inputs., context., persona., vars., or record.",
            )
        )


def check_expression(expr: Any, path: str) -> list[SpecError]:
    """Statically validate a JSONLogic expression against the allow-list, depth, node count, and var paths."""
    errors: list[SpecError] = []
    node_count = 0
    node_limit_reported = False

    def walk(node: Any, depth: int) -> None:
        nonlocal node_count, node_limit_reported
        node_count += 1
        if node_count > MAX_NODES:
            if not node_limit_reported:
                node_limit_reported = True
                errors.append(
                    SpecError(
                        code="safety_jsonlogic",
                        path=path,
                        message=f"JSONLogic expression exceeds maximum of {MAX_NODES} nodes.",
                    )
                )
            return

        if depth > MAX_DEPTH:
            errors.append(
                SpecError(
                    code="safety_jsonlogic",
                    path=path,
                    message=f"JSONLogic expression exceeds maximum nesting depth of {MAX_DEPTH}.",
                )
            )
            return

        if isinstance(node, dict):
            if len(node) != 1:
                errors.append(
                    SpecError(
                        code="safety_jsonlogic",
                        path=path,
                        message="JSONLogic operation object must have exactly one operator key.",
                    )
                )
                return
            op, arg = next(iter(node.items()))
            if op not in ALLOWED_OPERATORS:
                errors.append(
                    SpecError(
                        code="safety_jsonlogic",
                        path=path,
                        message=f"JSONLogic operator '{op}' is not allowed.",
                    )
                )
                return

            if op == "var":
                if isinstance(arg, list):
                    if not arg or len(arg) > 2:
                        errors.append(
                            SpecError(
                                code="safety_jsonlogic",
                                path=path,
                                message="JSONLogic 'var' list form must have 1 or 2 arguments.",
                            )
                        )
                        return
                    _check_var_path(arg[0], path, errors)
                    if len(arg) == 2:
                        walk(arg[1], depth + 1)
                else:
                    _check_var_path(arg, path, errors)
                return

            if op == "missing":
                if isinstance(arg, list):
                    for item in arg:
                        _check_var_path(item, path, errors)
                else:
                    _check_var_path(arg, path, errors)
                return

            if isinstance(arg, list):
                for item in arg:
                    walk(item, depth + 1)
            else:
                walk(arg, depth + 1)
            return

        if isinstance(node, list):
            for item in node:
                walk(item, depth + 1)
            return

        if not isinstance(node, (str, int, float, bool)) and node is not None:
            errors.append(
                SpecError(
                    code="safety_jsonlogic",
                    path=path,
                    message="JSONLogic expression contains an unsupported value type.",
                )
            )

    walk(expr, 1)
    return errors


def _to_number(value: Any) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        if math.isnan(value) or math.isinf(value):
            raise EngineError("invalid_number", "Numeric value must be finite.")
        return float(value)
    if isinstance(value, str):
        try:
            num = float(value.strip())
        except ValueError:
            raise EngineError("invalid_number", f"Cannot convert {value!r} to number.") from None
        if math.isnan(num) or math.isinf(num):
            raise EngineError("invalid_number", "Numeric value must be finite.")
        return num
    if value is None:
        return 0.0
    raise EngineError("invalid_number", "Expected numeric value.")


def _normalize_number(num: float) -> int | float:
    if num.is_integer():
        return int(num)
    return num


def _is_truthy(value: Any) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, (str, list, dict)):
        return len(value) > 0
    return bool(value)


def _soft_equal(a: Any, b: Any) -> bool:
    if type(a) is type(b):
        return bool(a == b)
    if isinstance(a, bool) or isinstance(b, bool):
        return (
            _to_number(a) == _to_number(b)
            if isinstance(a, (int, float, bool)) and isinstance(b, (int, float, bool))
            else False
        )
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    if (isinstance(a, (int, float)) and isinstance(b, str)) or (isinstance(a, str) and isinstance(b, (int, float))):
        try:
            return _to_number(a) == _to_number(b)
        except EngineError:
            return False
    return bool(a == b)


def _strict_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return float(a) == float(b)
    return type(a) is type(b) and bool(a == b)


def _resolve_var(path: Any, data: dict[str, Any], default: Any = None) -> Any:
    if not isinstance(path, str) or not _VAR_PATH_RE.match(path):
        raise EngineError("var_path_not_allowed", "JSONLogic var path is not allowed.")
    cur: Any = data
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return default if cur is None and default is not None else cur


def _compare_chain(op: str, vals: list[Any]) -> bool:
    if len(vals) < 2:
        return False
    for left, right in zip(vals, vals[1:], strict=False):
        if isinstance(left, str) and isinstance(right, str):
            a: Any = left
            b: Any = right
        else:
            a = _to_number(left)
            b = _to_number(right)
        if op == ">" and not (a > b):
            return False
        if op == ">=" and not (a >= b):
            return False
        if op == "<" and not (a < b):
            return False
        if op == "<=" and not (a <= b):
            return False
    return True


def evaluate(expr: Any, data: dict[str, Any], *, budget: OpBudget | None = None, max_ops: int = MAX_EVAL_OPS) -> Any:
    """Deterministically evaluate a JSONLogic expression restricted to ALLOWED_OPERATORS."""
    op_budget = budget if budget is not None else OpBudget(remaining=max_ops)

    def _eval(node: Any) -> Any:
        op_budget.consume(1)

        if isinstance(node, list):
            return [_eval(item) for item in node]

        if not isinstance(node, dict):
            return node

        if len(node) != 1:
            raise EngineError("invalid_expression", "JSONLogic object must have exactly one operator.")

        op, raw_args = next(iter(node.items()))
        if op not in ALLOWED_OPERATORS:
            raise EngineError("operator_not_allowed", f"Operator '{op}' is not allowed.")

        args = raw_args if isinstance(raw_args, list) else [raw_args]

        if op == "var":
            if not args or len(args) > 2:
                raise EngineError("invalid_expression", "var requires 1 or 2 arguments.")
            var_path = _eval(args[0])
            default_val = _eval(args[1]) if len(args) == 2 else None
            return _resolve_var(var_path, data, default_val)

        if op == "missing":
            missing_keys: list[str] = []
            for raw_key in args:
                key = _eval(raw_key)
                if not isinstance(key, str) or not _VAR_PATH_RE.match(key):
                    raise EngineError("var_path_not_allowed", "JSONLogic missing path is not allowed.")
                cur: Any = data
                found = True
                for part in key.split("."):
                    if isinstance(cur, dict) and part in cur and cur[part] is not None and cur[part] != "":
                        cur = cur[part]
                    else:
                        found = False
                        break
                if not found:
                    missing_keys.append(key)
            return missing_keys

        if op == "if":
            i = 0
            while i < len(args) - 1:
                if _is_truthy(_eval(args[i])):
                    return _eval(args[i + 1])
                i += 2
            return _eval(args[-1]) if len(args) % 2 == 1 else None

        if op == "and":
            result: Any = True
            for item in args:
                result = _eval(item)
                if not _is_truthy(result):
                    return result
            return result

        if op == "or":
            result = False
            for item in args:
                result = _eval(item)
                if _is_truthy(result):
                    return result
            return result

        if op == "!":
            return not _is_truthy(_eval(args[0]) if args else False)

        if op == "!!":
            return _is_truthy(_eval(args[0]) if args else False)

        evaled = [_eval(a) for a in args]

        if op == "==":
            return len(evaled) >= 2 and _soft_equal(evaled[0], evaled[1])
        if op == "===":
            return len(evaled) >= 2 and _strict_equal(evaled[0], evaled[1])
        if op == "!=":
            return len(evaled) >= 2 and not _soft_equal(evaled[0], evaled[1])
        if op == "!==":
            return len(evaled) >= 2 and not _strict_equal(evaled[0], evaled[1])

        if op in (">", ">=", "<", "<="):
            return _compare_chain(op, evaled)

        if op == "max":
            if not evaled:
                raise EngineError("invalid_expression", "max requires at least one argument.")
            return _normalize_number(max(_to_number(v) for v in evaled))

        if op == "min":
            if not evaled:
                raise EngineError("invalid_expression", "min requires at least one argument.")
            return _normalize_number(min(_to_number(v) for v in evaled))

        if op == "+":
            return _normalize_number(sum(_to_number(v) for v in evaled))

        if op == "-":
            if not evaled:
                raise EngineError("invalid_expression", "- requires at least one argument.")
            if len(evaled) == 1:
                return _normalize_number(-_to_number(evaled[0]))
            return _normalize_number(_to_number(evaled[0]) - _to_number(evaled[1]))

        if op == "*":
            prod = 1.0
            for v in evaled:
                prod *= _to_number(v)
            return _normalize_number(prod)

        if op == "/":
            if len(evaled) < 2:
                raise EngineError("invalid_expression", "/ requires two arguments.")
            denom = _to_number(evaled[1])
            if denom == 0.0:
                raise EngineError("division_by_zero", "Division by zero.")
            return _normalize_number(_to_number(evaled[0]) / denom)

        if op == "%":
            if len(evaled) < 2:
                raise EngineError("invalid_expression", "% requires two arguments.")
            denom = _to_number(evaled[1])
            if denom == 0.0:
                raise EngineError("division_by_zero", "Modulo by zero.")
            return _normalize_number(_to_number(evaled[0]) % denom)

        if op == "in":
            if len(evaled) < 2:
                return False
            needle, haystack = evaled[0], evaled[1]
            if isinstance(haystack, str):
                return str(needle) in haystack
            if isinstance(haystack, list):
                return needle in haystack
            return False

        if op == "cat":
            return "".join("" if v is None else str(v) for v in evaled)

        if op == "substr":
            if len(evaled) < 2:
                raise EngineError("invalid_expression", "substr requires at least 2 arguments.")
            text = "" if evaled[0] is None else str(evaled[0])
            start = int(_to_number(evaled[1]))
            if len(evaled) >= 3 and evaled[2] is not None:
                length = int(_to_number(evaled[2]))
                if length < 0:
                    end = len(text) + length
                    return text[start:end]
                if start < 0:
                    start = max(0, len(text) + start)
                return text[start : start + length]
            return text[start:]

        raise EngineError("operator_not_allowed", f"Operator '{op}' is not allowed.")

    return _eval(expr)
