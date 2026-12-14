"""One formative check per course anchor. Only project authorized lesson evidence."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from os_agent_system.modules.learning.checkpoints import CheckpointFact

from .course_agent_context import AgentContext, static_lessons
from .course_agent_contract import AgentAsk, ImageAsk


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    result: dict[str, Any] = json.loads(
        (Path(__file__).parent / "data" / "lesson_checks.json").read_text("utf-8")
    )
    return result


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
    return {"id": code, **catalog()["rules"][code], "evidence_ids": ids[:4]}


def choose_teaching_move(facts: list[CheckpointFact], anchor: str, path: str) -> str | None:
    """Use the evidence of the current lesson only. Never export an answer or score."""
    own = [f for f in facts if f.point_id == anchor and f.path_type == path]
    if any(f.latest_correct is False for f in own):
        return "并排比较两个只差一个条件的例子，先让学生指出哪一步分叉。"
    if any(f.delayed_passed for f in own):
        return "给一个跨情境的边界例子，邀请学生讲清规则的适用范围。"
    if any(f.independent_transfer for f in own):
        return "让学生先回忆判断依据，再改变一个条件检验能否迁移。"
    if any(f.transfer_passed for f in own):
        return "先隐去中间步骤，请学生独立说出下一步，再按需补提示。"
    if own:
        return "示范一个关键判断，换个例子让学生尝试。"
    return None


def guidance(check: dict[str, Any]) -> dict[str, Any]:
    # The answer and the later transfer probe are held back from the tutor.
    return {
        "concept": check["concept"],
        "prerequisite": check["prior"],
        "distinction": check["reason"],
        "candidate_evidence": check["evidence_ids"],
    }
