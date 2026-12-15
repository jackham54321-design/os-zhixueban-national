"""Pure lesson decisions shared by the site and the offline course pack."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

DAY = 86400


@dataclass(frozen=True)
class Probe:
    question: str
    answer: str
    alternative: str
    reason: str
    trace: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            not all(x.strip() for x in (self.question, self.answer, self.alternative, self.reason))
            or self.answer.strip().casefold() == self.alternative.strip().casefold()
        ):
            raise ValueError("需要题干、两个不同答案和解释")

    def present(self, salt: str, step: int) -> tuple[dict[str, object], int]:
        index = hashlib.sha256(f"{salt}:{step}".encode()).digest()[0] % 2
        choices = [self.answer, self.alternative]
        if index:
            choices.reverse()
        return {"question": self.question, "choices": choices}, index


@dataclass(frozen=True)
class Lens:
    terms: tuple[str, ...]
    left: str
    right: str
    stretch: Probe

    def __post_init__(self) -> None:
        if not self.terms or not all(t.strip() for t in (*self.terms, self.left, self.right)):
            raise ValueError("缺少术语或对照")
        if self.left == self.right:
            raise ValueError("对照必须不同")


def route(history: list[bool | None]) -> str:
    """Keep delayed material separate even when a learner asks for help."""
    if not history:
        return "diagnose"
    if len(history) == 1:
        return "stretch" if history[0] is True else "foundation"
    if len(history) == 2:
        return "recall"
    if len(history) == 3 and history[-1] is not True:
        return "foundation"
    raise ValueError("本轮已经完成")


def progress(history: list[bool | None], now: int) -> tuple[str, int]:
    if len(history) == 1:
        return "transfer", 0
    if len(history) == 2:
        return "recall", now + DAY
    if len(history) == 3 and history[-1] is not True:
        return "retry", now + DAY
    return ("done" if history[-1] else "relearn"), 0
