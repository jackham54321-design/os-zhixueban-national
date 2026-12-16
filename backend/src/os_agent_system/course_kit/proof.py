"""Check small, explicit expressions, with bounded exact arithmetic and no eval."""

from __future__ import annotations

import ast
import re
from fractions import Fraction

NUMBER = re.compile(r"(?<![0-9.])[0-9]+(?:\.[0-9]+)?(?![0-9.])")


def calculate(expression: str, question: str) -> Fraction:
    """Literals must be present in the question; 0, 1 and 100 are allowed constants."""
    if not (1 <= len(expression) <= 120 and re.fullmatch(r"[0-9.+*/() -]+", expression)):
        raise ValueError("unsupported expression")
    tokens = NUMBER.findall(expression)
    if len(tokens) > 16 or any(len(n) > 12 for n in tokens):
        raise ValueError("oversize")
    known = {Fraction(n) for n in NUMBER.findall(question) if len(n) <= 12} | {0, 1, 100}
    if any(Fraction(n) not in known for n in tokens):
        raise ValueError("unbound input")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except (SyntaxError, RecursionError) as exc:
        raise ValueError("invalid expression") from exc
    if not isinstance(tree.body, ast.BinOp) or len(tokens) < 2:
        raise ValueError("missing computation")

    def visit(node: ast.AST) -> Fraction:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            text = ast.get_source_segment(expression.strip(), node) or ""
            if NUMBER.fullmatch(text):
                return Fraction(text)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -visit(node.operand)
        if isinstance(node, ast.BinOp):
            a, b = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if isinstance(node.op, ast.Div) and b:
                return a / b
        raise ValueError("unsupported operation")

    return visit(tree.body)


def check_options(expression: str, stem: str, right: str, wrong: str) -> str:
    """Show support only for exact numeric options. Never extrapolate to semantic truth."""
    val = calculate(expression, stem)
    if not all(re.fullmatch(r"-?\d{1,15}(?:\.\d{1,12})?", s) for s in (right, wrong)):
        raise ValueError("non-numeric options")
    if Fraction(right) != val or Fraction(wrong) == val:
        raise ValueError("wrong or ambiguous key")
    return f"{expression} = {val}"
