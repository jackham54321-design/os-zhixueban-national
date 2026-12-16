"""Deterministic warnings. Never evaluate model expressions or infer missing units."""

from __future__ import annotations

import re
from decimal import Decimal, DecimalException, localcontext

from .author import Card

NUMBER = r"\d{1,14}(?:\.\d{1,12})?"
PRODUCT = rf"{NUMBER}(?:[*/]{NUMBER})*"
SUM = rf"[+-]?{PRODUCT}(?:[+-]{PRODUCT})*"
EQUATION = re.compile(rf"(?<![a-zA-Z0-9_.+*/^)-])({SUM})=([+-]?{NUMBER})(?![a-zA-Z0-9_.+*/^(-])")
PRIVATE = re.compile(
    r"quote_id|(?:材料|原文|段落|evidence|passage)\s*[#第]?\s*\d+|让我重新|修正后|修正选项",
    re.I,
)


def arithmetic_warning(text: str) -> bool:
    value = (
        text.replace(r"\times", "*").replace("\u00d7", "*").replace("÷", "/").replace("\u2212", "-")
    )
    value = re.sub(r"\s+", "", value)
    value = re.sub(rf"(?<=\d)\(({NUMBER})\)", r"*\1", value)
    with localcontext() as ctx:
        ctx.prec = 48
        for m in EQUATION.finditer(value):
            expr, result = m.groups()
            if not any(op in expr[1:] for op in "*/+-") or len(expr) > 220:
                continue
            try:
                total = Decimal(0)
                for term in re.findall(rf"[+-]?{PRODUCT}", expr):
                    parts = re.split(r"([*/])", term)
                    subtotal = Decimal(parts[0])
                    for op, n in zip(parts[1::2], parts[2::2], strict=True):
                        subtotal = subtotal * Decimal(n) if op == "*" else subtotal / Decimal(n)
                    total += subtotal
                expected = Decimal(result)
                if abs(total - expected) > Decimal("0.5").scaleb(-len(result.partition(".")[2])):
                    return True
            except DecimalException:
                return True
    return False


def warnings(card: Card) -> list[str]:
    _, right, wrong, why = card
    issues = []
    if PRIVATE.search(" ".join(card)) or any(
        ord(c) < 32 and c not in "\t\n\r" for v in card for c in v
    ):
        issues.append("有内部编号、编辑痕迹或异常字符，请改为自足表述")
    if arithmetic_warning(right) or arithmetic_warning(why):
        issues.append("标答或解析中的算式不一致，请复算并确认单位")
    if right.rstrip("。 .") == wrong.rstrip("。 ."):
        issues.append("两个选项可能只差标点")
    return issues
