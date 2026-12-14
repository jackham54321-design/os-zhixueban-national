"""A read-only, scoped decision for the current lesson. No chats or scores are written."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.learning.checkpoints import CheckpointFact, load_checkpoint_facts
from os_agent_system.modules.learning.models import LearningEvent, WrongBookEntry
from os_agent_system.modules.qa.course_agent_authority import AgentAuthority
from os_agent_system.modules.qa.course_agent_context import approved_course_points
from os_agent_system.modules.qa.course_agent_contract import AgentPage
from os_agent_system.modules.qa.course_agent_graph import KnowledgeGraph, load_course_graph
from os_agent_system.modules.qa.course_agent_retrieval import RetrievalDocument
from os_agent_system.modules.qa.tutor_tracking import forecast


@dataclass(frozen=True)
class Decision:
    mode: str
    reason: str
    prompt: str
    target: str | None = None


def prerequisite_path(graph: KnowledgeGraph, point: str, unresolved: set[str]) -> list[str]:
    """Only traverse approved prerequisite edges. Suggested order is not transitive."""
    incoming: dict[str, list[str]] = {}
    for edge in graph.edges:
        if edge.kind == "prerequisite":
            incoming.setdefault(edge.target, []).append(edge.source)
    queue = deque([[point]])
    visited = {point}
    while queue:
        chain = queue.popleft()
        if len(chain) > 3:
            continue
        for src in sorted(incoming.get(chain[0], [])):
            if src in visited:
                continue
            visited.add(src)
            if src in unresolved:
                return [src, *chain]
            queue.append([src, *chain])
    return []


def decide(
    point: str,
    path: str,
    facts: list[CheckpointFact],
    open_counts: Counter[str],
    graph: KnowledgeGraph | None,
) -> Decision | None:
    """Only make claims supported by independent, course-owned evidence."""
    relevant = [f for f in facts if f.path_type == path]
    own = [f for f in relevant if f.point_id == point]
    unresolved = {f.point_id for f in relevant if f.latest_correct is False}
    unresolved.update(k for k, v in open_counts.items() if v > 0)
    if point in unresolved:
        reason = (
            f"本节还有 {open_counts[point]} 道错题待解决。"
            if open_counts[point]
            else "本节有一道课内练习，最近一次还没答对。"
        )
        if path == "beginner" and graph:
            chain = prerequisite_path(graph, point, unresolved)
            if len(chain) > 2:
                titles = {n.key: n.title for n in graph.nodes}
                return Decision(
                    "prerequisite",
                    reason
                    + "可以依次回看 "
                    + " → ".join(titles[k] for k in chain)
                    + "。起点也有未解决的练习。",
                    "请从先修概念出发，逐步检查推到本节结论需要的条件，先问我第一步。",
                    chain[0],
                )
            edges = sorted(
                (
                    e
                    for e in graph.edges
                    if e.target == point
                    and e.source != point
                    and e.source in unresolved
                    and e.kind in ("prerequisite", "recommended_before")
                ),
                key=lambda e: (e.kind != "prerequisite", e.key),
            )
            if edges:
                edge = edges[0]
                link = "前置课" if edge.kind == "prerequisite" else "建议先读的课"
                return Decision(
                    "prerequisite",
                    reason + f"{link}里也有未解决的练习。",
                    "请先帮我找出这节课的前置知识，用一个小问题检查我卡在哪个条件，先别给答案。",
                    edge.source,
                )
        return Decision(
            "contrast",
            reason,
            "请用两个只差一个条件的例子，帮我检查这节课最容易混淆的判断。先让我作答。",
        )
    if any(f.delayed_passed for f in own):
        return Decision("quiet", "已独立通过隔日复习。", "直接回应当前疑问，不主动追加练习。")
    if any(f.independent_transfer for f in own):
        return Decision(
            "recall",
            "你已独立做对本课的新题，暂未记录到隔日复习通过。",
            "请把这节课的一个条件反过来，等我说出判断依据再讲解。",
        )
    if any(f.transfer_passed for f in own):
        return Decision(
            "independent",
            "本课有做对的变式题，还没有独立通过的记录。",
            "请换一组条件让我独立试一次，先不给提示，等我回答。",
        )
    if any(f.latest_correct is True for f in own):
        return Decision(
            "transfer",
            "本课有做对的练习，还没有完成变式题的记录。",
            "请给我一道只改变一个条件的新题，等我作答后再核对。",
        )
    return None


# Server-assessed field identifiers only. No answer values, reflections or user text.
_PAGING_STEPS = {
    "pageSize": ("页面大小", "物理内存的字节数和等大页框数"),
    "processSize": ("进程大小", "末页是否占满"),
    "starts": ("各页物理起始地址", "页框号与起点地址的区别"),
    "page": ("逻辑页号", "逻辑地址除以页大小的商"),
    "offset": ("页内偏移", "余数是否小于一页的字节数"),
    "frame": ("物理页框号", "页表的行与对应的页框"),
    "physical": ("物理地址", "页框起点与原页内偏移"),
}


def paging_step(session: Session, user_id: str, ids: list[str]) -> tuple[str, str] | None:
    if not ids:
        return None
    fields = session.scalar(
        select(LearningEvent.payload["result"]["incorrect_fields"])
        .where(
            LearningEvent.user_id == user_id,
            LearningEvent.id.in_(ids),
            LearningEvent.event_type == "checkpoint_attempted",
        )
        .order_by(LearningEvent.occurred_at.desc(), LearningEvent.id.desc())
        .limit(1)
    )
    if not isinstance(fields, list):
        return None
    return next((info for key, info in _PAGING_STEPS.items() if key in fields), None)


def lesson_decision(
    session: Session,
    user_id: str,
    authority: AgentAuthority,
    page: AgentPage,
    *,
    graph_enabled: bool,
) -> dict[str, Any] | None:
    point = page.point_source_id
    if (
        authority.teacher
        or authority.bank
        or page.formal_assessment
        or not point
        or page.exam_question_id
        or page.school_question_id
        or page.path_type not in ("beginner", "exam_408")
        or not authority.binding_id
    ):
        return None
    rows = approved_course_points(session, version=authority.version, stage_ids=authority.stage_ids)
    nodes = {p.source_id: (p.name, s) for p, s in rows.values()}
    if point not in nodes or (page.stage_source_id and nodes[point][1] != page.stage_source_id):
        return None
    facts = load_checkpoint_facts(
        session, user_id, [authority.course.id], [authority.version.id], [authority.binding_id]
    )
    counts: Counter[str] = Counter()
    for ids in session.scalars(
        select(WrongBookEntry.knowledge_point_source_ids).where(
            WrongBookEntry.user_id == user_id,
            WrongBookEntry.course_id == authority.course.id,
            WrongBookEntry.content_version_id == authority.version.id,
            WrongBookEntry.course_path_binding_id == authority.binding_id,
            WrongBookEntry.status == "open",
        )
    ):
        counts.update(set(ids).intersection(nodes))
    graph = None
    if (
        graph_enabled
        and page.path_type == "beginner"
        and (
            counts[point]
            or any(
                f.point_id == point and f.path_type == page.path_type and f.latest_correct is False
                for f in facts
            )
        )
    ):
        graph = load_course_graph(
            session,
            authority.version,
            [(p, stage, RetrievalDocument(p.source_id, p.name)) for p, stage in rows.values()],
        )
    action = decide(point, page.path_type, facts, counts, graph)
    if action is None:
        return None
    result: dict[str, Any] = {"mode": action.mode, "reason": action.reason, "prompt": action.prompt}
    if any(f.path_type == page.path_type and f.point_id == point for f in facts):
        prediction = forecast(
            session,
            user_id,
            authority,
            page.path_type,
            point,
            {key: stage for key, (_, stage) in nodes.items()},
        )
        if prediction.n:
            result["evidence"] = (
                f"本阶段首次无提示作答 {prediction.n} 题，答对 {prediction.hits} 题。"
            )
        if prediction.actionable and action.mode not in ("quiet", "prerequisite"):
            if prediction.probability < 0.5:
                result["prompt"] = "先用一个最小例子检查前提，再让我独立试一次。"
            elif prediction.probability >= 0.8 and action.mode in ("transfer", "recall"):
                result["prompt"] = "请换一个陌生情境，让我先独立解释条件和结论，暂不给提示。"
    if action.mode == "contrast" and point == "KP-04-021" and page.path_type == "beginner":
        step = paging_step(
            session,
            user_id,
            [
                f.latest_event_id
                for f in facts
                if f.point_id == point
                and f.path_type == page.path_type
                and f.latest_correct is False
            ],
        )
        if step:
            label, condition = step
            result.update(
                reason=f"你有一道练习的「{label}」还没算对。先检查{condition}。",
                prompt=f"我想练习「{label}」。请围绕{condition}换一道题，先让我试。",
            )
    if action.target and action.target in nodes:
        title, stage = nodes[action.target]
        result.update(
            title=title,
            url="/learn/points/"
            + quote(action.target, safe="")
            + "?"
            + urlencode(
                {"courseId": authority.course.id, "pathType": page.path_type, "stageId": stage}
            ),
        )
    return result
