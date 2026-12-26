"""Derive today's suggestions from the same course binding. Never writes grades."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.learning.checkpoints import load_checkpoint_facts
from os_agent_system.modules.learning.models import WrongBookEntry

from .course_agent_authority import AgentAuthority
from .course_agent_context import static_lessons
from .course_agent_contract import AgentPage
from .lesson_checks import catalog, practice_code

DAY = 86400


def schedule(
    allowed: dict[str, str],
    tracks: dict[str, dict[str, Any]],
    missed: set[str],
    passed: set[str],
    now: int,
) -> dict[str, Any]:
    today = (now + 28800) // DAY
    rules = catalog()["rules"]
    actions = []
    next_due = []
    finished = 0
    chapters: set[str] = set()
    for position, point in enumerate(allowed):
        track = tracks.get(point, {})
        code = practice_code(point, track)
        if not code or code not in rules:
            continue
        due = track.get("due", 0)
        phase = track.get("phase")
        if (
            phase in ("done", "relearn", "recall", "retry")
            and (track.get("last", 0) + 28800) // DAY == today
        ):
            finished += 1
            chapters.add(code.split("-")[0])
        if phase in ("done", "relearn"):
            continue
        if due > now:
            next_due.append(due)
            continue
        if phase in ("recall", "retry"):
            rank = 0
            reason = "隔天再做一道" if phase == "recall" else "复练上次的难点"
        elif phase == "transfer":
            rank = 1
            reason = "接着做变式"
        elif point in missed:
            rank = 2
            reason = "有待解决的练习"
        elif point in passed:
            rank = 3
            reason = "换个条件自测"
        else:
            rank = 4
            reason = "试一道诊断题"
        actions.append((rank, due, position, point, code, reason))
    selected: list[dict[str, Any]] = []
    remaining = max(0, 3 - finished)
    while actions and len(selected) < remaining:
        # Diversify within the same priority, without pushing due work back.
        best = min(actions, key=lambda x: (x[0], x[1], x[4].split("-")[0] in chapters, x[2]))
        actions.remove(best)
        rank, _, _, point, code, reason = best
        chapters.add(code.split("-")[0])
        selected.append(
            {
                "point": point,
                "title": rules[code]["concept"],
                "reason": reason,
                "minutes": 2 if rank <= 1 else 4,
                "due": rank == 0,
            }
        )
    return {"completed": finished, "tasks": selected, "next_due": min(next_due, default=None)}


def plan(
    session: Session,
    user_id: str,
    authority: AgentAuthority,
    page: AgentPage,
    allowed: dict[str, str],
    tracks: dict[str, dict[str, Any]],
    now: int,
) -> dict[str, Any] | None:
    if not allowed or page.point_source_id or page.school_topic or page.formal_assessment:
        return None
    path = page.path_type
    facts = load_checkpoint_facts(
        session, user_id, [authority.course.id], [authority.version.id], [authority.binding_id]
    )
    missed = {f.point_id for f in facts if f.path_type == path and f.latest_correct is False}
    passed = {f.point_id for f in facts if f.path_type == path and f.latest_correct is True}
    if not authority.bank:
        for ids in session.scalars(
            select(WrongBookEntry.knowledge_point_source_ids).where(
                WrongBookEntry.user_id == user_id,
                WrongBookEntry.course_id == authority.course.id,
                WrongBookEntry.content_version_id == authority.version.id,
                WrongBookEntry.course_path_binding_id == authority.binding_id,
                WrongBookEntry.status == "open",
            )
        ):
            missed.update(set(ids or ()).intersection(allowed))
    order = {key: i for i, key in enumerate(catalog()["anchors"])}
    ordered = dict(sorted(allowed.items(), key=lambda row: order.get(row[0], len(order))))
    result = schedule(ordered, tracks, missed, passed, now)
    school = {x["key"]: x["url"] for x in static_lessons()} if authority.bank else {}
    for item in result["tasks"]:
        key = item.pop("point")
        params = {"courseId": authority.course.id, "pathType": path, "tutor": "ask"}
        if allowed[key]:
            params["stageId"] = allowed[key]
        item["url"] = (
            school.get(key, "/learn/points/" + quote(key, safe="")) + "?" + urlencode(params)
        )
    return result if result["tasks"] or result["completed"] or result["next_due"] else None
