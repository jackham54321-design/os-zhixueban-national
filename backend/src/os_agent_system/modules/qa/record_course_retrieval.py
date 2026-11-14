from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import (
    KnowledgePoint,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    StageBlueprint,
)
from os_agent_system.modules.qa.source_retrieval import search_terms

MAX_SELECTED_POINTS = 3
PROGRESS_MARKERS = (
    "下一步",
    "学习情况",
    "学习档案",
    "错题数量",
    "未解决错题",
    "到期复习",
    "我该做什么",
    "该做什么",
)


@dataclass(frozen=True)
class RecordCourseHit:
    point: KnowledgePoint
    layered: LayeredContent
    stage_source_id: str
    score: int


def is_progress_question(question: str) -> bool:
    return any(marker in question for marker in PROGRESS_MARKERS)


def list_approved_stage_source_ids(
    session: Session,
    *,
    content_version_id: str,
) -> tuple[str, ...]:
    rows = session.execute(
        select(LearningStage.source_id)
        .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
        .where(
            LearningStage.content_version_id == content_version_id,
            LearningStage.parameter_status == "approved",
            StageBlueprint.content_version_id == content_version_id,
            StageBlueprint.parameter_status == "approved",
        )
        .order_by(LearningStage.stage_order, LearningStage.source_id)
    ).scalars()
    return tuple(dict.fromkeys(rows))


def has_exclusive_unscoped_match(
    session: Session,
    *,
    content_version_id: str,
    question: str,
    in_scope_stage_source_ids: tuple[str, ...],
) -> bool:
    question_terms = search_terms(question)
    if not question_terms:
        return False

    scoped_point_ids = set(
        session.scalars(
            select(LearningStageKnowledgePoint.knowledge_point_id)
            .join(
                LearningStage,
                LearningStage.id == LearningStageKnowledgePoint.stage_id,
            )
            .join(
                StageBlueprint,
                StageBlueprint.stage_id == LearningStage.id,
            )
            .where(
                LearningStageKnowledgePoint.content_version_id
                == content_version_id,
                LearningStage.content_version_id == content_version_id,
                LearningStage.parameter_status == "approved",
                LearningStage.source_id.in_(in_scope_stage_source_ids or ("",)),
                StageBlueprint.content_version_id == content_version_id,
                StageBlueprint.parameter_status == "approved",
            )
        )
    )
    rows = session.execute(
        select(KnowledgePoint, LayeredContent)
        .join(
            LayeredContent,
            LayeredContent.knowledge_point_id == KnowledgePoint.id,
        )
        .where(
            KnowledgePoint.content_version_id == content_version_id,
            KnowledgePoint.review_status == "approved",
            LayeredContent.content_version_id == content_version_id,
            LayeredContent.review_status == "approved",
        )
    ).all()
    in_scope_best = 0
    unscoped_best = 0
    scoped_named = 0
    unscoped_named = 0
    normalized_question = unicodedata.normalize("NFKC", question).casefold()
    for point, layered in rows:
        named = 0
        for raw_name in (point.name, *(point.aliases or ())):
            name = unicodedata.normalize("NFKC", raw_name).strip().casefold()
            if len(name) < 2:
                continue
            # Match named concepts before scoring incidental wording in long excerpts.
            # ASCII abbreviations must not match inside unrelated words (OS/cost).
            pattern = re.escape(name)
            if name[0].isascii() and name[0].isalnum():
                pattern = r"(?<![a-z0-9_])" + pattern
            if name[-1].isascii() and name[-1].isalnum():
                pattern += r"(?![a-z0-9_])"
            if re.search(pattern, normalized_question):
                named = max(named, len(name))
        if point.id in scoped_point_ids:
            scoped_named = max(scoped_named, named)
        else:
            unscoped_named = max(unscoped_named, named)
        score = len(question_terms & search_terms(_searchable_text(point, layered)))
        if score <= 0:
            continue
        if point.id in scoped_point_ids:
            in_scope_best = max(in_scope_best, score)
        else:
            unscoped_best = max(unscoped_best, score)
    if scoped_named and not unscoped_named:
        return False
    return unscoped_best > in_scope_best


def _searchable_text(point: KnowledgePoint, layered: LayeredContent) -> str:
    aliases = " ".join(point.aliases or ())
    return " ".join(
        part
        for part in (
            point.name,
            aliases,
            point.learning_objective or "",
            layered.beginner_explanation or "",
            layered.reinforcement_explanation or "",
        )
        if part
    )


def select_record_course_hits(
    session: Session,
    *,
    content_version_id: str,
    stage_source_ids: tuple[str, ...],
    question: str,
) -> tuple[RecordCourseHit, ...]:
    question_terms = search_terms(question)
    if not question_terms or not stage_source_ids:
        return ()

    rows = session.execute(
        select(
            KnowledgePoint,
            LayeredContent,
            LearningStage.source_id,
            LearningStage.stage_order,
        )
        .join(
            LearningStageKnowledgePoint,
            LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
        )
        .join(
            LearningStage,
            LearningStage.id == LearningStageKnowledgePoint.stage_id,
        )
        .join(
            StageBlueprint,
            StageBlueprint.stage_id == LearningStage.id,
        )
        .join(
            LayeredContent,
            LayeredContent.knowledge_point_id == KnowledgePoint.id,
        )
        .where(
            KnowledgePoint.content_version_id == content_version_id,
            KnowledgePoint.review_status == "approved",
            LearningStage.content_version_id == content_version_id,
            LearningStage.parameter_status == "approved",
            LearningStage.source_id.in_(stage_source_ids),
            StageBlueprint.content_version_id == content_version_id,
            StageBlueprint.parameter_status == "approved",
            LayeredContent.content_version_id == content_version_id,
            LayeredContent.review_status == "approved",
        )
        .order_by(
            LearningStage.stage_order,
            KnowledgePoint.source_id,
            LayeredContent.source_id,
        )
    ).all()

    best_by_point: dict[str, RecordCourseHit] = {}
    for point, layered, stage_source_id, _stage_order in rows:
        score = len(question_terms & search_terms(_searchable_text(point, layered)))
        if score <= 0:
            continue
        existing = best_by_point.get(point.id)
        if existing is None or score > existing.score:
            best_by_point[point.id] = RecordCourseHit(
                point=point,
                layered=layered,
                stage_source_id=stage_source_id,
                score=score,
            )

    ranked = sorted(
        best_by_point.values(),
        key=lambda hit: (-hit.score, hit.point.source_id),
    )
    return tuple(ranked[:MAX_SELECTED_POINTS])
