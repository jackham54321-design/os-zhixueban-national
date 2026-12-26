"""One formative check per course anchor. Only project authorized lesson evidence."""

from __future__ import annotations

import json
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from os_agent_system.modules.learning.checkpoints import CheckpointFact

from .course_agent_context import AgentContext, static_lessons
from .course_agent_contract import AgentAsk, ImageAsk
from .tutor_policy import decide


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    result: dict[str, Any] = json.loads(
        (Path(__file__).parent / "data" / "lesson_checks.json").read_text("utf-8")
    )
    return result


_PREVIOUS = {
    "essential:buffering-basics": "06-025",
    "essential:file-basics": "07-026",
    "problem:file-linked": "07-031",
}


def practice_code(point: str, state: dict[str, Any]) -> str | None:
    current = catalog()["anchors"].get(point)
    if point in _PREVIOUS and state.get("outcomes") and not state.get("lesson_code"):
        return _PREVIOUS[point]
    if point in _PREVIOUS and state.get("lesson_code") == _PREVIOUS[point]:
        return _PREVIOUS[point]
    return str(current) if current else None


def lesson_check(request: AgentAsk, context: AgentContext, limited: bool) -> dict[str, Any] | None:
    page = request.page
    if (
        limited
        or page.formal_assessment
        or request.tool_problem
        or request.prepare_problem
        or isinstance(request, ImageAsk)
        or page.school_question_id
        or page.exam_question_id
        or request.use_my_answer
        or not context.topics
    ):
        return None
    anchor = page.school_topic if page.path_type == "final_review" else page.point_source_id
    if not anchor:
        return None
    if page.path_type == "final_review":
        path = next((row["url"] for row in static_lessons() if row["key"] == anchor), None)
    else:
        prefix = "KP-" if page.path_type == "beginner" else "OS408-"
        if not anchor.startswith(prefix):
            return None
        path = "/learn/points/" + anchor
    if not path or not any(
        item.kind == "lesson"
        and item.title == context.topics[0]
        and urlsplit(item.url).path == path
        for item in context.resources
    ):
        return None
    ids = [
        e.id
        for e in context.evidence
        if e.id not in context.heading_evidence_ids
        and urlsplit(e.url).path == path
        and e.text.strip() != context.topics[0]
    ]
    code = catalog()["anchors"].get(anchor)
    if not ids or not code:
        return None
    return {"id": code, **catalog()["rules"][code], "evidence_ids": ids}


def choose_teaching_move(facts: list[CheckpointFact], anchor: str, path: str) -> str | None:
    """Use the evidence of the current lesson only. Never export an answer or score."""
    move = decide(anchor, path, facts, Counter(), None)
    return move.prompt if move else None


def guidance(check: dict[str, Any]) -> dict[str, Any]:
    # The answer and the later transfer probe are held back from the tutor.
    return {
        "concept": check["concept"],
        "prerequisite": check["prior"],
        "distinction": check["reason"],
        "candidate_evidence": check["evidence_ids"][:4],
    }
