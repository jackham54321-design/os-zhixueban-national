"""A second, independent screen. Flags are not answer keys or edits."""

from __future__ import annotations

from .author import STAGES
from .mentor import Generate
from .portable import Data
from .verification import ask


def screen(items: Data, model: Generate) -> dict[str, str]:
    if not 1 <= len(items) <= 12:
        raise ValueError("limit")
    raw = ask(
        model,
        "请逐题独立复算，不看出处编号，不打总分。四列是题干、标答、干扰项、解析。"
        "从学生角度寻找能推翻标答的最小反例。若有数学错误、解释自相矛盾、隐含前提"
        "致结论不是唯一、量纲或符号冲突、两项皆错、公式损坏，写出具体反例或计算。"
        "若仅有风格偏好、提及出处编号但自足、或难度低，仍算通过。不要猜测缺陷。"
        "按键逐项输出 JSON 对象。每个值必须是字符串，无实质问题仅写 OK，否则用一句话指出硬伤。",
        items,
    )
    answers = {}
    for key in items:
        note = raw.get(key)
        if not isinstance(note, str) or not 0 < len(note.strip()) <= 500:
            raise ValueError("invalid verdict")
        if note.strip().upper() not in {"OK", "OK.", "OK。"}:
            answers[key] = note.strip()
    return answers


def cross_check(report: Data, model: Generate) -> Data:
    """Only flag the current visible version. Never erase the earlier assessment."""
    if report["status"] != "complete":
        return report
    items = {str(i): getattr(report["unit"], s) for i, s in enumerate(STAGES, 1)}
    try:
        flags = screen(items, model)
    except (ValueError, RuntimeError, OSError, RecursionError):
        return {**report, "status": "partial"}
    checks = dict(report["checks"])
    for i, s in enumerate(STAGES, 1):
        note = flags.get(str(i))
        if note:
            current = checks[s]
            checks[s] = {
                **current,
                "priority": True,
                "agree": False,
                "note": (current["note"] + "。 " if current["priority"] else "") + note,
                "second_opinion": True,
            }
    return {**report, "checks": checks}
