"""Opt-in formative practice. No grade writes, free text, or model calls."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from os_agent_system.course_kit import progress, route

from .course_agent_authority import AgentAuthority
from .course_agent_context import approved_course_points, static_lessons
from .course_agent_contract import AgentPage
from .lesson_checks import catalog, practice_code
from .study_tools import (
    BankerProblem,
    BankerProcess,
    PageEntry,
    PagingProblem,
    ReplacementProblem,
    solve_study_problem,
)
from .tutor_lenses import lenses, stretch


@lru_cache(maxsize=1)
def cases() -> dict[str, list[list[str]]]:
    result: dict[str, list[list[str]]] = json.loads(
        (Path(__file__).parent / "data" / "tutor_cases.json").read_text("utf8")
    )
    return result


def scope(session: Session, authority: AgentAuthority, page: AgentPage) -> dict[str, str]:
    if (
        authority.teacher
        or page.formal_assessment
        or page.exam_question_id
        or page.school_question_id
        or not authority.binding_id
    ):
        return {}
    if authority.bank and page.path_type == "final_review":
        return {row["key"]: "" for row in static_lessons()}
    if page.path_type not in ("beginner", "exam_408"):
        return {}
    rows = approved_course_points(session, version=authority.version, stage_ids=authority.stage_ids)
    prefix = "KP-" if page.path_type == "beginner" else "OS408-"
    return {p.source_id: stage for p, stage in rows.values() if p.source_id.startswith(prefix)}


def lesson(page: AgentPage, allowed: dict[str, str]) -> str | None:
    key = page.school_topic if page.path_type == "final_review" else page.point_source_id
    if (
        not key
        or key not in allowed
        or (allowed[key] and page.stage_source_id and allowed[key] != page.stage_source_id)
    ):
        return None
    return key if catalog()["anchors"].get(key) in cases() else None


def challenge(code: str, step: int, salt: str) -> tuple[dict[str, Any], int, str, list[str]]:
    rule = catalog()["rules"][code]
    trace = []
    if step == 0:
        prompt = rule["claim"]
        choices = ["成立", "不成立"]
        expected = 0 if rule["correct"] else 1
        explanation = rule["reason"]
    else:
        pair = cases()[code]
        index = (step - 1) % 2
        prompt = pair[index][0]
        choices = [row[1] for row in pair]
        expected = index
        explanation = (
            f"这次选「{choices[index]}」。对照一下，"
            f"{pair[1 - index][0]}，对应「{choices[1 - index]}」。"
        )
        if code == "05-009":
            # Keep the second scenario entirely hidden on the first run.
            run = solve_study_problem(
                ReplacementProblem(
                    kind="replacement",
                    algorithm="LRU" if index else "FIFO",
                    frame_count=3,
                    references=[2, 3, 1, 2, 4] if index else [1, 2, 3, 1, 4],
                )
            )
            expected = choices.index("页 " + str(run["steps"][-1]["values"]["evicted"]))
            trace = [s["detail"] for s in run["steps"]]
            explanation = run["assumptions"][1]
        elif code == "03-050":
            run = solve_study_problem(
                BankerProblem(
                    kind="banker",
                    available=[1 if index else 2],
                    processes=[
                        BankerProcess(name="A", allocation=[1], maximum=[3]),
                        BankerProcess(name="B", allocation=[1], maximum=[3 if index else 4]),
                    ],
                )
            )
            expected = 0 if run["outcome"] == "safe" else 1
            trace = [s["detail"] for s in run["steps"]]
            explanation = "用可用量和剩余需求比较。找不到安全序列也不能断言已经死锁。"
        elif code == "04-021":
            run = solve_study_problem(
                PagingProblem(
                    kind="paging",
                    address=515 if index else 2051,
                    page_size=512 if index else 1024,
                    page_unit="B",
                    page_table=[PageEntry(page=1, frame=2) if index else PageEntry(page=2)],
                )
            )
            expected = choices.index(str(run["facts"]["physical_address" if index else "offset"]))
            trace = [s["detail"] for s in run["steps"]][: None if index else 2]
            explanation = "余数是偏移。拼接物理地址时，替换页号，保留偏移。"
        elif step == 1:
            explanation = f"本题对应「{choices[index]}」。判断时先看{rule['prior']}。"
        distractors = {
            "04-021": ("2", "515"),
            "02-023": ("2 件", "3 件"),
            "03-003": ("10", "3"),
            "04-011": ("6", "10"),
            "05-015": ("4 页", "4 页"),
            "07-028": ("4096 块", "16 块"),
            "08-034": ("0 块", "1 块"),
            "05-009": ("页 2", "页 2"),
        }
        if code in distractors:
            choices[1 - expected] = distractors[code][index]
        if hashlib.sha256(f"{salt}:{step}".encode()).digest()[0] % 2:
            choices.reverse()
            expected = 1 - expected
    return {"question": prompt, "choices": choices}, expected, explanation, trace


def _selected(
    code: str, outcomes: list[bool | None], salt: str
) -> tuple[dict[str, Any], int, str, list[str]]:
    if route(outcomes) == "stretch":
        item = stretch(code, salt)
        quiz, expected = item.present(salt, len(outcomes))
        return quiz, expected, item.reason, list(item.trace)
    return challenge(code, len(outcomes), salt)


def project(point: str, state: dict[str, Any], now: int, salt: str) -> dict[str, Any]:
    code = practice_code(point, state)
    if not code:
        raise ValueError("无对应课程")
    rule = catalog()["rules"][code]
    step = len(state.get("outcomes", []))
    phase = state.get("phase", "diagnose")
    view: dict[str, Any] = {"concept": rule["concept"], "phase": phase, "step": step}
    outcomes = state.get("outcomes", [])
    if phase == "transfer":
        view["guidance"] = (
            "判断正确。现在多考虑一个条件，独立试试。"
            if outcomes[0]
            else f"先找出「{rule['prior']}」这个条件，再看下面的情境。"
        )
    elif phase == "recall" and state.get("due", 0) > now:
        view["guidance"] = (
            "刚才的变式答对了。隔天再独立试一题。"
            if outcomes[-1]
            else f"今天先回看「{rule['prior']}」，明天再试一道新题。"
        )
    elif phase == "retry":
        view["guidance"] = "先回看判断依据，再用基础情境复练。"
    if phase in ("done", "relearn"):
        return view
    if state.get("due", 0) > now:
        return {**view, "phase": "waiting", "due": state["due"]}
    quiz, _, _, _ = _selected(code, outcomes, salt)
    if phase == "transfer":
        view["level"] = route(outcomes)
    key = hashlib.sha256(
        json.dumps([salt, point, state, quiz], sort_keys=True).encode()
    ).hexdigest()
    return {**view, **quiz, "key": key}


def advance(
    point: str, state: dict[str, Any], now: int, salt: str, choice: int | None
) -> tuple[dict[str, Any], dict[str, Any]]:
    code = practice_code(point, state)
    if not code:
        raise ValueError("无对应课程")
    outcomes = state.get("outcomes", [])
    quiz, expected, explanation, trace = _selected(code, outcomes, salt)
    matched = choice == expected
    updated = [*outcomes, matched if choice is not None else None]
    phase, due = progress(updated, now)
    new = {
        "point": point,
        "lesson_code": code,
        "phase": phase,
        "outcomes": updated,
        "due": due,
    }
    return new, {
        "matched": matched,
        "answer": quiz["choices"][expected],
        "why": explanation,
        "trace": trace,
        **({"contrast": [lenses()[code].left, lenses()[code].right]} if not matched else {}),
        "next": project(point, new, now, salt),
    }
