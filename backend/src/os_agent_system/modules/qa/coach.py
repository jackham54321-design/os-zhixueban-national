"""Read-only tutoring for page replacement. No scores, prompts or raw images stored."""

# ruff: noqa: RUF001
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Literal

from .study_tools import Count, ReplacementProblem, ToolInput, solve_study_problem


class Challenge(ToolInput):
    problem: ReplacementProblem
    prediction: Count | Literal["hit", "empty", "unsure"]
    transfer: bool = False


# Small, explicit teaching ontology. The edges select a prerequisite and an
# observable counterexample. They are not assertions about a learner's mind.
RULES = {
    "FIFO": ("装入顺序", "命中不改变装入顺序。最早装入且仍在内存的页先离开。"),
    "LRU": ("最近访问", "命中也算访问。比较驻留页最后一次出现的位置，最久未用的页先离开。"),
    "OPT": ("未来访问", "向后看下一次使用。此后不再出现的页都可以换出。"),
}
COURSE = {"resident": "KP-05-024", "order": "KP-05-027"}


@dataclass(frozen=True)
class TeachingRule:
    prerequisite: str
    invariant: str
    check: str
    terms: tuple[str, ...]


# Only references already admitted to this request can enter this projection.
# Concepts and observation predicates are independent of document labels.
def grounding(result: dict[str, Any], evidence: list[tuple[str, str]]) -> dict[str, Any]:
    outcome = result["outcome"]
    if result["kind"] == "paging":
        if outcome == "address_out_of_range":
            rule = TeachingRule(
                "地址空间", "先检查逻辑地址上界，再查表", "是否越界？", ("越界", "逻辑地址")
            )
        elif outcome != "translated":
            rule = TeachingRule(
                "页表项",
                "缺少页表项不等于有效位为零",
                "是否明确给出驻留状态？",
                ("缺页", "有效位", "页表项"),
            )
        else:
            rule = TeachingRule(
                "页内偏移",
                "页框替换页号，偏移不变",
                "两地址对页大小取余是否相同？",
                ("页框", "页内偏移", "页内地址"),
            )
    elif result["kind"] == "banker":
        if outcome in ("request_wait", "request_exceeds_need"):
            rule = TeachingRule(
                "申请向量",
                "先查 Need 再查 Available",
                "哪一列先超出上限？",
                ("Need", "Available", "资源申请"),
            )
        else:
            rule = TeachingRule(
                "安全性检查",
                "各列 Need 均不大于 Work 才能模拟完成",
                "完成后归还的是哪组向量？",
                ("安全序列", "银行家", "Work"),
            )
    else:
        algorithm = result["input"]["algorithm"]
        concept, invariant = RULES[algorithm]
        rule = TeachingRule(
            concept, invariant, "这次命中会改变下一次换出的页吗？", (algorithm, concept)
        )
    ids = [
        key for key, text in evidence if any(t.casefold() in text.casefold() for t in rule.terms)
    ]
    return {
        "schema": "os-teaching-rules-1",
        "outcome": outcome,
        "prerequisite": rule.prerequisite,
        "constraint": rule.invariant,
        "check": rule.check,
        "candidate_ids": ids[:3],
        "next_action": "clarify" if result["status"] == "needs_input" else "verify",
    }


def decision(values: dict[str, Any]) -> Literal["hit", "empty"] | int:
    if values["hit"]:
        return "hit"
    return int(values["evicted"]) if values["evicted"] is not None else "empty"


def paired_task(p: ReplacementProblem, focus: str, expected: str | int) -> dict[str, Any]:
    # Target either hit vs. empty-frame load or the change in eviction order.
    start = (max(p.references) + 1) % 90
    a, b, c, d, e = range(start, start + 5)
    if focus == "resident":
        refs = [a, b, a, c] if expected == "hit" else [c, b, c, b]
    elif p.algorithm == "OPT":
        refs = [a, b, c, b, a, d, e]
    else:
        refs = [a, b, c, b, a, d] if len(p.references) % 2 else [a, b, c, a, d, b, e]
    return {"kind": "replacement", "algorithm": p.algorithm, "frame_count": 3, "references": refs}


def coach_events(task: Challenge, result: dict[str, Any]) -> Iterator[dict[str, Any]]:
    p = task.problem
    rows = [step["values"] for step in result["steps"]]
    yield {"event": "trace", "algorithm": p.algorithm, "rows": rows}
    other = "LRU" if p.algorithm == "FIFO" else "FIFO"
    comparison = solve_study_problem(p.model_copy(update={"algorithm": other}))
    alternate = [step["values"] for step in comparison["steps"]]
    split = next(
        (
            i
            for i, (a, b) in enumerate(zip(rows, alternate, strict=True))
            if decision(a) != decision(b)
        ),
        None,
    )
    yield {"event": "compare", "algorithm": other, "rows": alternate, "split": split}
    predicted = task.prediction
    expected = decision(rows[-1])
    before = rows[-2]["frames"] if len(rows) > 1 else [None] * p.frame_count
    tie = p.algorithm == "OPT" and isinstance(expected, int) and predicted in before
    correct = predicted == expected or tie
    rule, hint = RULES[p.algorithm]
    if expected == "hit":
        observation = "访问的页已经在内存里，命中时不会发生换出。"
    elif expected == "empty":
        observation = "这是一次缺页，但还有空框。装入新页即可，不用淘汰。"
    elif p.algorithm == "OPT":
        observation = "最后一步没有后续访问，换出任意驻留页都成立。图中只演示一种。"
    else:
        previous = p.references[:-1]
        if p.algorithm == "LRU":
            at = len(previous) - previous[::-1].index(expected)
            observation = f"页 {expected} 上次出现在第 {at} 次访问，之后再没被用到。"
        else:
            at = max(
                i + 1
                for i, row in enumerate(rows[:-1])
                if row["reference"] == expected and not row["hit"]
            )
            observation = f"页 {expected} 在第 {at} 次访问时装入，此后一直驻留。"
    focus = (
        "resident"
        if (
            isinstance(expected, str)
            or predicted in ("hit", "empty")
            or (isinstance(predicted, int) and predicted not in before)
        )
        else "order"
    )
    if focus == "resident":
        rule = "驻留状态"
        hint = "先看访问前的页框。页已在内存就命中；不在才缺页，只有占满时才换出。"
    same_start = len(rows) < 2 or rows[-2]["frames"] == alternate[-2]["frames"]
    if not correct and same_start and predicted == decision(alternate[-1]) and p.algorithm != "OPT":
        observation += f" 你的选择与 {other} 在这一步的结果一致。"
    if correct:
        action = "stop" if task.transfer else "transfer"
    else:
        action = "rebuild" if focus == "resident" else "contrast"
    yield {
        "event": "decision",
        "correct": correct,
        "expected": expected,
        "action": action,
        "rule": rule,
        "hint": hint,
        "observation": observation,
        "concept": COURSE[focus],
        "prerequisite": COURSE["resident"],
        "next": None if action == "stop" else paired_task(p, focus, expected),
    }
