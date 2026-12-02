
"""Safe calculator.

Expressions are parsed with Python's ast module and walked against an
allowlist. The eval builtin and exec are never used, so a model cannot
smuggle in imports, attribute access, or other Python code.
"""

from __future__ import annotations

import ast
import math
import operator
import re
import statistics
from typing import Any

from services.errors import AgentError
from tools.context import ToolContext

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}

_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_CONSTANTS = {"pi": math.pi, "e": math.e}
_MAX_ABS_RESULT = 1_000_000_000_000

# Safe mathematical constants that do not need to appear in the goal.
_SAFE_NUMBERS = {100.0}


def _pct_change(old: float, new: float) -> float:
    if old == 0:
        raise ZeroDivisionError("division by zero")
    return ((new - old) / old) * 100


def _require_args(name: str, args: list[float], minimum: int) -> None:
    if len(args) < minimum:
        raise AgentError(
            f"{name} needs at least {minimum} number(s).",
            "invalid_arguments",
        )


def _sum(*args: float) -> float:
    _require_args("sum", list(args), 1)
    return float(sum(args))


def _mean(*args: float) -> float:
    _require_args("mean", list(args), 1)
    return float(statistics.mean(args))


def _median(*args: float) -> float:
    _require_args("median", list(args), 1)
    return float(statistics.median(args))


def _min(*args: float) -> float:
    _require_args("min", list(args), 1)
    return float(min(args))


def _max(*args: float) -> float:
    _require_args("max", list(args), 1)
    return float(max(args))


_FUNCTIONS = {
    "sum": _sum,
    "mean": _mean,
    "median": _median,
    "min": _min,
    "max": _max,
    "round": round,
    "abs": abs,
    "pct_change": _pct_change,
}


def allowed_numbers(
    text: str,
    prior_values: list[float] | None = None,
) -> set[float]:
    """Numbers allowed from goals, sources, prior results, and safe constants."""
    allowed: set[float] = set(_SAFE_NUMBERS)

    for token in re.findall(r"-?\d+(?:\.\d+)?", text or ""):
        number = float(token)
        allowed.add(number)
        allowed.add(abs(number))

    for value in prior_values or []:
        number = float(value)
        allowed.add(number)
        allowed.add(abs(number))

    return allowed


def _literal_allowed(value: float, allowed: set[float]) -> bool:
    for item in allowed:
        scale = max(1.0, abs(item))
        if abs(item - value) <= 1e-6 * scale:
            return True
    return False


def _reject(message: str) -> None:
    raise AgentError(message, "invalid_arguments")


class _Evaluator(ast.NodeVisitor):
    """Walk an expression tree and reject anything outside the allowlist."""

    def __init__(self, allowed: set[float]) -> None:
        self.allowed = allowed

    def visit(self, node: ast.AST) -> float:
        return super().visit(node)

    def generic_visit(self, node: ast.AST) -> float:
        _reject(f"Unsupported syntax: {type(node).__name__}.")
        return 0.0

    def visit_Expression(self, node: ast.Expression) -> float:
        return self.visit(node.body)

    def visit_Constant(self, node: ast.Constant) -> float:
        if isinstance(node.value, bool) or not isinstance(
            node.value, (int, float)
        ):
            _reject("Only numeric literals are allowed.")

        value = float(node.value)

        if not _literal_allowed(value, self.allowed):
            _reject(
                f"Number {node.value} is not in the goal, retrieved text, "
                "prior results, or safe constants."
            )

        return value

    def visit_Name(self, node: ast.Name) -> float:
        if node.id not in _CONSTANTS:
            _reject(f"Name '{node.id}' is not allowed.")
        return float(_CONSTANTS[node.id])

    def visit_UnaryOp(self, node: ast.UnaryOp) -> float:
        if type(node.op) not in _UNARY_OPS:
            _reject("Unsupported unary operator.")

        return float(
            _UNARY_OPS[type(node.op)](self.visit(node.operand))
        )

    def visit_BinOp(self, node: ast.BinOp) -> float:
        if type(node.op) not in _BIN_OPS:
            _reject("Unsupported operator.")

        left = self.visit(node.left)
        right = self.visit(node.right)

        if type(node.op) in {ast.Div, ast.Mod} and right == 0:
            raise AgentError("division by zero", "invalid_arguments")

        if type(node.op) is ast.Pow and abs(right) > 8:
            _reject("Exponent is too large.")

        try:
            value = _BIN_OPS[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise AgentError(
                "division by zero",
                "invalid_arguments",
            ) from exc

        return float(value)

    def visit_Call(self, node: ast.Call) -> float:
        if (
            not isinstance(node.func, ast.Name)
            or node.func.id not in _FUNCTIONS
        ):
            _reject("Unsupported function.")

        if node.keywords:
            _reject("Keyword arguments are not allowed.")

        args: list[Any] = []

        for index, arg in enumerate(node.args):
            if (
                node.func.id == "round"
                and index == 1
                and isinstance(arg, ast.Constant)
                and isinstance(arg.value, int)
                and not isinstance(arg.value, bool)
                and 0 <= arg.value <= 6
            ):
                args.append(arg.value)
                continue

            args.append(self.visit(arg))

        try:
            value = _FUNCTIONS[node.func.id](*args)

        except ZeroDivisionError as exc:
            raise AgentError(
                "division by zero",
                "invalid_arguments",
            ) from exc

        except statistics.StatisticsError as exc:
            raise AgentError(str(exc), "invalid_arguments") from exc

        except AgentError:
            raise

        except TypeError as exc:
            raise AgentError(
                f"Invalid arguments for {node.func.id}.",
                "invalid_arguments",
            ) from exc

        return float(value)


def calculate(
    expression: str,
    allowed_text: str,
    prior_values: list[float] | None = None,
) -> float:
    """Evaluate one expression. Raises AgentError when the expression is unsafe."""
    cleaned = (expression or "").strip()

    if not cleaned or len(cleaned) > 200:
        _reject("Calculator expression is empty or too long.")

    if cleaned == "USE_CONTEXT":
        _reject(
            "Calculator expression was not resolved from sourced numbers."
        )

    try:
        tree = ast.parse(cleaned, mode="eval")
    except SyntaxError as exc:
        raise AgentError(
            f"Invalid expression: {exc}",
            "invalid_arguments",
        ) from exc

    allowed = allowed_numbers(allowed_text, prior_values)
    value = _Evaluator(allowed).visit(tree)

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _reject("Expression did not return a number.")

    if (
        not math.isfinite(float(value))
        or abs(float(value)) > _MAX_ABS_RESULT
    ):
        _reject("Result is not a finite number in the supported range.")

    return float(value)


class CalculatorTool:
    """Registry entry for real arithmetic on sourced numbers."""

    name = "calculator"

    description = (
        "Evaluate addition, subtraction, multiplication, division, powers, "
        "modulo, parentheses, sum, mean, median, min, max, round, abs, "
        "and pct_change. Numbers must come from the goal, search text, "
        "prior results, pi/e, or approved safe mathematical constants."
    )

    argument_schema = {
        "type": "object",
        "properties": {
            "expression": {"type": "string"},
            "explanation": {"type": "string"},
        },
        "required": ["expression"],
    }

    def execute(
        self,
        arguments: dict,
        context: ToolContext | None = None,
    ) -> dict:
        context = context or ToolContext()

        expression = str(
            arguments.get("expression", "")
        ).strip()

        value = calculate(
            expression,
            context.allowed_text,
            context.prior_values,
        )

        supplied = str(
            arguments.get("explanation") or ""
        ).strip()

        explanation = supplied or f"Evaluated {expression} = {value}."

        return {
            "expression": expression,
            "value": value,
            "explanation": explanation,
            "simulated": False,
        }
