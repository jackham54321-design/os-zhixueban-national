"""Plan from the supplied source before authoring. No target-course prompts or keys."""

# ruff: noqa: RUF001
from __future__ import annotations

import re
from typing import Any

from .author import STAGES, Unit
from .checks import warnings
from .mentor import Generate
from .portable import Data
from .proof import check_options
from .verification import ask, collect

HEADING = re.compile(r"^(?:#{1,4}\s+|[0-9]{1,3}\.[0-9]{1,2}[.)]?\s+)(.{3,90})$", re.M)


def plan(pool: dict[str, Data]) -> dict[str, Data]:
    rows = [(k, v) for k, v in pool.items() if v["kind"] == "book"]
    if not rows:
        raise ValueError("missing book")
    # Select definitions and complete paragraphs within each consecutive slice.
    groups = min(16, len(rows))
    selected = {}

    def rank(item: tuple[str, Data]) -> float:
        t: str = item[1]["text"]
        words = re.findall(r"[a-zA-Z]{3,}|[\u3400-\u9fff]", t)
        return (
            min(len(words), 45)
            + 8
            * bool(
                re.search(
                    r"\b(is|are|means|defined|because|when|must|if|therefore|only)\b|指的是|称为|只有|如果",
                    t,
                    re.I,
                )
            )
            + 6 * bool(re.search(r"[.。!?]$", t))
            - 10 * (t.count("\n") > 7)
        )

    for i in range(groups):
        part = rows[i * len(rows) // groups : (i + 1) * len(rows) // groups]
        for k, v in sorted(part, key=rank, reverse=True)[:2]:
            selected[k] = v
    for kind in ("slides", "exercises"):
        other = [(k, v) for k, v in pool.items() if v["kind"] == kind]
        if other:
            for i in range(min(4, len(other))):
                k, v = other[(2 * i + 1) * len(other) // (2 * min(4, len(other)))]
                selected[k] = v
    return {str(i): item for i, item in enumerate(selected.values(), 1)}


def outline(data: Data, index: int) -> list[str]:
    card = data["cards"][index]
    pages = next(f["pages"] for f in data["files"] if f["sha"] == card["book"])
    headings = []
    for p in pages[card["start"] : card["end"]]:
        for title in HEADING.findall(p):
            clean = title.strip()
            if len(clean.split()) < 14 and any(c.isalpha() for c in clean):
                headings.append(clean)
        if len(headings) >= 12 or (len(headings) >= 3 and len(p) < 1600):
            break
    return list(dict.fromkeys(headings))[:12]


def planned(data: Data, index: int, model: Generate) -> dict[str, Any]:
    base = data["cards"][index]["unit"]
    excerpts = plan(collect(data, index))
    syllabus = outline(data, index)
    previous = {str(i + 1): c["unit"]["title"] for i, c in enumerate(data["cards"][:index])}
    specs = dict(
        terms=["原文关键词", "译名"],
        prior=[],
        misconception="误区",
        correction="简明纠正",
        **{
            s: dict(
                goal="具体学习目标",
                source=1,
                question="题干",
                correct="正确项",
                wrong="干扰项",
                why="一句可复查的推导",
                calc="",
            )
            for s in STAGES
        },
    )
    payload = dict(
        schema=specs,
        title=base["title"],
        outline=syllabus,
        previous=previous,
        passages={k: dict(text=v["text"], kind=v["kind"]) for k, v in excerpts.items()},
    )
    instruction = (
        "请按 schema 精确输出一讲中文课程。先从目录和原文规划最重要的三个不同考点（优先一般规律，"
        "不追问叙事细节）。四道题合起来必须实质覆盖这三个目标。diagnose 辨析，foundation 基础操作，"
        "stretch 陌生条件下独立应用，recall 换个场景延迟复习。每题选一个能支撑结论的 book 段落，"
        "source 只能填 passages 的一个整数键。课件、练习只作参考。prior 仅填必需的 previous 编号。"
        "题干须自足，明确适用前提、单位及边界，给两个等长可信选项。禁止术语照抄题、模糊比较、绝对化、"
        "依赖原图或上下文、答案标记、内部编号、编辑过程、LaTeX。解释具体反驳干扰项，不给学生题外推断。"
        "若本节适合计算，至少一题用可精确复算的简洁数字，题干列全数值，calc 只写用这些数值的"
        "四则表达式，限半角 +-*/() 和数字，选项仅为两个不同的精确有限小数或整数，单位写进题干。"
        "非数值题 calc 必须为空串。若不能保证计算可验，请改用真实情景考条件判断。"
        "四个题目对象所有字段除 source 外都必须为字符串。仅输出 JSON。"
    )
    raw = ask(model, instruction, payload)
    checks = {}
    stages = {}
    seen = set()
    for s in STAGES:
        row = raw.get(s)
        if not isinstance(row, dict):
            raise ValueError("invalid item")
        probe = tuple(
            str(row[k])
            if k in ("correct", "wrong") and type(row.get(k)) in (int, float)
            else row.get(k)
            for k in ("question", "correct", "wrong", "why")
        )
        if not all(isinstance(t, str) and 0 < len(t.strip()) <= 500 for t in probe):
            raise ValueError("invalid fields")
        stem, right, wrong, why = (str(t).strip() for t in probe)
        stages[s] = (stem, right, wrong, why)
        notes = warnings(stages[s])
        goal = row.get("goal")
        if not isinstance(goal, str) or not 1 <= len(goal) <= 120:
            raise ValueError("invalid goal")
        ref = row.get("source")
        ref = ref[0] if isinstance(ref, list) and len(ref) == 1 else ref
        proof = excerpts.get(str(ref))
        if not proof or proof["kind"] != "book":
            proof = None
            notes.append("未找到对应教材依据")
        else:
            seen.add(str(ref))
        calculation = ""
        expr = row.get("calc")
        if isinstance(expr, str) and expr.strip():
            try:
                calculation = check_options(expr.strip(), stem, right, wrong)
            except ValueError:
                notes.append("算式、数值来源或选项唯一性未通过")
        elif all(re.fullmatch(r"[-+.\d% ]+", opt) for opt in (right, wrong)):
            notes.append("数值题缺少可复算的算式")
        checks[s] = dict(
            goal=goal,
            proof=proof,
            calculation=calculation,
            priority=bool(notes),
            agree=not notes,
            note="。".join(notes)
            or (
                "数值已复算，建模前提仍需核对"
                if calculation
                else "已定位原文，请核对推论与适用条件"
            ),
        )
    terms = raw.get("terms")
    prior = raw.get("prior")
    if not isinstance(terms, list) or not isinstance(prior, list):
        raise ValueError("invalid outline")
    words = [w.strip() for w in terms if isinstance(w, str) and 0 < len(w.strip()) <= 64][:9]
    if not any(w.casefold() in base["body"].casefold() for w in words):
        words.insert(0, base["quote"][:30])
    links = list(
        dict.fromkeys(
            base["course"] + " / " + previous[str(v)] for v in prior if str(v) in previous
        )
    )
    unit = Unit.model_validate(
        {
            **base,
            **stages,
            "terms": words,
            "requires": links[:2],
            "correction": raw.get("correction"),
            "misconception": raw.get("misconception"),
        }
    )
    return dict(
        unit=unit,
        checks=checks,
        outline=syllabus,
        distinct_sources=len(seen),
        evidence_first=True,
        adopted=False,
        first=[s for s in STAGES if not checks[s]["agree"]],
    )
