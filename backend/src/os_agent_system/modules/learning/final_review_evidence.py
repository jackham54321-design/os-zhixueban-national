from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from os_agent_system.modules.learning.schemas import LearningNextTaskRead

FinalReviewTypeGroup = Literal["objective", "expression", "integrated"]
_TYPE_GROUP_WEIGHTS: Mapping[FinalReviewTypeGroup, int] = MappingProxyType(
    {"objective": 1, "expression": 2, "integrated": 3}
)


class FinalReviewEvidenceError(ValueError):
    """The immutable V3 score evidence is incomplete or internally inconsistent."""


@dataclass(frozen=True)
class PrimaryQuestionMapping:
    question_source_id: str
    knowledge_point_source_id: str
    chapter_order: int


@dataclass(frozen=True)
class FinalReviewQuestionEvidence:
    question_source_id: str
    score: float
    type_group: FinalReviewTypeGroup
    correct: bool


@dataclass(frozen=True)
class KnowledgePointEvidence:
    knowledge_point_source_id: str
    chapter_order: int
    weighted_average_score: float
    evidence_weight: int
    error_count: int
    evidence_count: int


@dataclass(frozen=True)
class ChapterEvidence:
    chapter_order: int
    weighted_average_score: float
    evidence_weight: int
    error_count: int
    evidence_count: int


@dataclass(frozen=True)
class FinalReviewEvidence:
    weighted_average_score: float | None
    evidence_weight: int
    evidence_count: int
    knowledge_points: Mapping[str, KnowledgePointEvidence]
    chapters: Mapping[int, ChapterEvidence]
    weak_knowledge_points: tuple[KnowledgePointEvidence, ...]
    weak_chapters: tuple[ChapterEvidence, ...]


@dataclass(frozen=True)
class KnowledgePointActionRoute:
    knowledge_point_source_id: str
    chapter_order: int
    title: str
    target_url: str
    stage_source_id: str | None
    lesson_route_id: str
    chapter_practice_title: str
    chapter_practice_target_url: str
    chapter_practice_stage_source_id: str


@dataclass(frozen=True)
class FinalReviewActionCandidate:
    kind: Literal["review_weak_point", "chapter_practice", "record"]
    title: str
    reason: str
    target_url: str
    stage_source_id: str | None
    target_knowledge_point_source_id: str | None = None
    record_task: LearningNextTaskRead | None = None


def _ordered_knowledge_points(
    values: Sequence[KnowledgePointEvidence],
) -> tuple[KnowledgePointEvidence, ...]:
    return tuple(
        sorted(
            values,
            key=lambda item: (
                item.weighted_average_score,
                -item.evidence_weight,
                -item.error_count,
                item.chapter_order,
                item.knowledge_point_source_id,
            ),
        )
    )


def _ordered_chapters(values: Sequence[ChapterEvidence]) -> tuple[ChapterEvidence, ...]:
    return tuple(
        sorted(
            values,
            key=lambda item: (
                item.weighted_average_score,
                -item.evidence_weight,
                -item.error_count,
                item.chapter_order,
            ),
        )
    )


def build_final_review_v3_evidence(
    attempts: Sequence[FinalReviewQuestionEvidence],
    mappings: Mapping[str, PrimaryQuestionMapping],
) -> FinalReviewEvidence:
    """Aggregate only authoritative V3 scores through exactly one primary point."""
    point_rows: dict[
        str, list[tuple[FinalReviewQuestionEvidence, PrimaryQuestionMapping]]
    ] = defaultdict(list)
    chapter_rows: dict[int, list[FinalReviewQuestionEvidence]] = defaultdict(list)
    total_weight = 0
    total_score = 0.0
    for attempt in attempts:
        mapping = mappings.get(attempt.question_source_id)
        if mapping is None:
            raise FinalReviewEvidenceError("primary_mapping_missing")
        if (
            mapping.question_source_id != attempt.question_source_id
            or not mapping.knowledge_point_source_id
            or mapping.chapter_order < 1
        ):
            raise FinalReviewEvidenceError("primary_mapping_invalid")
        if not 0 <= attempt.score <= 1:
            raise FinalReviewEvidenceError("authoritative_score_invalid")
        weight = _TYPE_GROUP_WEIGHTS.get(attempt.type_group)
        if weight is None:
            raise FinalReviewEvidenceError("type_group_invalid")
        point_rows[mapping.knowledge_point_source_id].append((attempt, mapping))
        chapter_rows[mapping.chapter_order].append(attempt)
        total_weight += weight
        total_score += attempt.score * weight

    point_evidence: dict[str, KnowledgePointEvidence] = {}
    for point_id, rows in point_rows.items():
        first_mapping = rows[0][1]
        if any(mapping.chapter_order != first_mapping.chapter_order for _, mapping in rows):
            raise FinalReviewEvidenceError("primary_mapping_inconsistent")
        weight = sum(_TYPE_GROUP_WEIGHTS[item.type_group] for item, _ in rows)
        point_evidence[point_id] = KnowledgePointEvidence(
            knowledge_point_source_id=point_id,
            chapter_order=first_mapping.chapter_order,
            weighted_average_score=sum(
                item.score * _TYPE_GROUP_WEIGHTS[item.type_group] for item, _ in rows
            )
            / weight,
            evidence_weight=weight,
            error_count=sum(not item.correct for item, _ in rows),
            evidence_count=len(rows),
        )

    chapter_evidence: dict[int, ChapterEvidence] = {}
    for chapter_order, chapter_attempts in chapter_rows.items():
        weight = sum(
            _TYPE_GROUP_WEIGHTS[item.type_group] for item in chapter_attempts
        )
        chapter_evidence[chapter_order] = ChapterEvidence(
            chapter_order=chapter_order,
            weighted_average_score=sum(
                item.score * _TYPE_GROUP_WEIGHTS[item.type_group]
                for item in chapter_attempts
            )
            / weight,
            evidence_weight=weight,
            error_count=sum(not item.correct for item in chapter_attempts),
            evidence_count=len(chapter_attempts),
        )
    return FinalReviewEvidence(
        weighted_average_score=(total_score / total_weight if total_weight else None),
        evidence_weight=total_weight,
        evidence_count=len(attempts),
        knowledge_points=MappingProxyType(dict(sorted(point_evidence.items()))),
        chapters=MappingProxyType(dict(sorted(chapter_evidence.items()))),
        weak_knowledge_points=_ordered_knowledge_points(tuple(point_evidence.values())),
        weak_chapters=_ordered_chapters(tuple(chapter_evidence.values())),
    )


def rank_final_review_v3_actions(
    evidence: FinalReviewEvidence,
    routes: Mapping[str, KnowledgePointActionRoute],
    fallback_tasks: Sequence[LearningNextTaskRead],
) -> tuple[FinalReviewActionCandidate, ...]:
    """Return at most two distinct V3 lessons and only then one record fallback."""
    candidates: list[FinalReviewActionCandidate] = []
    seen_lessons: set[str] = set()
    for point in evidence.weak_knowledge_points:
        route = routes.get(point.knowledge_point_source_id)
        if route is None or route.lesson_route_id in seen_lessons:
            continue
        seen_lessons.add(route.lesson_route_id)
        candidates.append(
            FinalReviewActionCandidate(
                kind="review_weak_point",
                title=f"复习薄弱点: {route.title}",
                reason="本次全课程诊断的正式得分证据显示这里需要优先补强。",
                target_url=route.target_url,
                stage_source_id=route.stage_source_id,
                target_knowledge_point_source_id=route.knowledge_point_source_id,
            )
        )
        if len(candidates) == 2:
            break
    if len(candidates) < 2 and evidence.weak_chapters:
        weakest = evidence.weak_chapters[0]
        chapter_route = next(
            (
                route
                for route in routes.values()
                if route.chapter_order == weakest.chapter_order
            ),
            None,
        )
        if chapter_route is not None:
            candidates.append(
                FinalReviewActionCandidate(
                    kind="chapter_practice",
                    title=chapter_route.chapter_practice_title,
                    reason="该章是本次正式诊断中最需要用换题验证的章节。",
                    target_url=chapter_route.chapter_practice_target_url,
                    stage_source_id=chapter_route.chapter_practice_stage_source_id,
                )
            )
    missing_routes = [
        point.knowledge_point_source_id
        for point in evidence.weak_knowledge_points
        if point.knowledge_point_source_id not in routes
    ]
    if missing_routes:
        raise FinalReviewEvidenceError("action_route_missing")
    if fallback_tasks and len(candidates) == 2:
        task = fallback_tasks[0]
        candidates.append(
            FinalReviewActionCandidate(
                kind="record",
                title=task.title,
                reason=task.reason,
                target_url=task.target_url,
                stage_source_id=None,
                record_task=task,
            )
        )
    return tuple(candidates[:3])
