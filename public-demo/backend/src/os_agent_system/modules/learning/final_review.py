from __future__ import annotations

from collections.abc import Callable
from typing import Literal, cast
from urllib.parse import urlencode

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
)
from os_agent_system.modules.learning.domain import STAGE_EVALUATION_VERSION
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_ALGORITHM_VERSION,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
    FINAL_REVIEW_PASS_LINE,
    FINAL_REVIEW_QUESTIONS_PER_CHAPTER,
    FINAL_REVIEW_V3_ALGORITHM_VERSION,
    FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
    FINAL_REVIEW_V3_TYPE_GROUP_TARGETS,
    FinalReviewCompositionError,
    final_review_v3_composition_digest,
    final_review_v3_type_group,
)
from os_agent_system.modules.learning.final_review_evidence import (
    FinalReviewEvidence,
    FinalReviewEvidenceError,
    FinalReviewQuestionEvidence,
    KnowledgePointActionRoute,
    PrimaryQuestionMapping,
    build_final_review_v3_evidence,
    rank_final_review_v3_actions,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningSession,
    QuestionAttempt,
    StageAttempt,
)
from os_agent_system.modules.learning.record import load_learning_record
from os_agent_system.modules.learning.schemas import (
    FinalReviewActionRead,
    FinalReviewAnchorRead,
    FinalReviewDiagnosisRead,
    FinalReviewRead,
    FinalReviewV3Read,
    LearningNextTaskRead,
    LearningRecordStageRead,
)


class FinalReviewScopeError(ValueError):
    def __init__(self, available_chapters: int, required_chapters: int) -> None:
        self.available_chapters = available_chapters
        self.required_chapters = required_chapters
        super().__init__("final_review_diagnosis_scope_incomplete")


class FinalReviewV3GovernanceError(ValueError):
    def __init__(self) -> None:
        super().__init__("final_review_v3_governance_incomplete")


FINAL_REVIEW_V3_AUTHORITATIVE_REVIEW_STATUSES = frozenset(
    {
        "not_required",
        "auto_accepted",
        "teacher_approved",
        "teacher_overridden",
    }
)
FINAL_REVIEW_V3_OPEN_REVIEW_STATUSES = (
    FINAL_REVIEW_V3_AUTHORITATIVE_REVIEW_STATUSES | {"pending_teacher"}
)


def final_review_v3_enabled(db: Session, *, content_version_id: str) -> bool:
    governance_rows = list(
        db.execute(
            select(
                QuestionGovernance.content_version_id,
                QuestionGovernance.review_difficulty_band,
                QuestionGovernance.standardized_type,
            )
            .join(Question, Question.id == QuestionGovernance.question_id)
            .where(
                Question.content_version_id == content_version_id,
                Question.review_status == "approved",
                QuestionGovernance.default_pool_eligible.is_(True),
            )
        ).tuples()
    )
    if not governance_rows:
        return False
    if any(
        governance_content_version_id != content_version_id
        for governance_content_version_id, _, _ in governance_rows
    ):
        raise FinalReviewV3GovernanceError()
    populated_bands = [band for _, band, _ in governance_rows if band is not None]
    if not populated_bands:
        return False
    if (
        len(populated_bands) != len(governance_rows)
        or any(band not in {"foundation", "core", "challenge"} for band in populated_bands)
    ):
        raise FinalReviewV3GovernanceError()
    try:
        for _, _, standardized_type in governance_rows:
            final_review_v3_type_group(standardized_type)
    except FinalReviewCompositionError as error:
        raise FinalReviewV3GovernanceError() from error
    return True


def _stage_url(stage_source_id: str, course_id: str) -> str:
    query = urlencode({"courseId": course_id, "pathType": "final_review"})
    return f"/learn/stages/{stage_source_id}?{query}"


def _with_final_path(target_url: str) -> str:
    separator = "&" if "?" in target_url else "?"
    return f"{target_url}{separator}pathType=final_review"


def _stage_source_id_from_url(target_url: str) -> str | None:
    path = target_url.split("?", maxsplit=1)[0]
    prefix = "/learn/stages/"
    return path.removeprefix(prefix) if path.startswith(prefix) else None


def _record_action(task: LearningNextTaskRead) -> FinalReviewActionRead:
    kind_by_record_kind = {
        "resume_stage": "continue_stage",
        "review_weak_point": "review_weak_point",
        "start_stage": "continue_stage",
        "consolidate_point": "consolidate_point",
        "review_route": "review_route",
    }
    return FinalReviewActionRead(
        kind=kind_by_record_kind[task.kind],
        title=task.title,
        reason=task.reason,
        target_url=_with_final_path(task.target_url),
        stage_source_id=_stage_source_id_from_url(task.target_url),
    )


def _ready_actions(
    *,
    course_id: str,
    record_tasks: list[LearningNextTaskRead],
    stages: list[LearningRecordStageRead],
) -> list[FinalReviewActionRead]:
    mapped_tasks = [_record_action(task) for task in record_tasks]
    retryable_stage = min(
        (stage for stage in stages if stage.status == "needs_remediation"),
        key=lambda stage: (
            stage.latest_score if stage.latest_score is not None else 1.0,
            stage.stage_order,
            stage.source_id,
        ),
        default=None,
    )
    if retryable_stage is None:
        return mapped_tasks[:3]

    actions = mapped_tasks[:2]
    actions.append(
        FinalReviewActionRead(
            kind="prepare_retest",
            title=f"补弱后换题重测 - {retryable_stage.chapter}",
            reason="这个阶段失败但仍可恢复，先完成薄弱点学习，再由原测试流程换题。",
            target_url=_stage_url(retryable_stage.source_id, course_id),
            stage_source_id=retryable_stage.source_id,
        )
    )
    return actions


def _approved_anchor_stages(
    db: Session,
    *,
    content_version_id: str,
    anchor_stage_source_ids: tuple[str, ...],
) -> list[LearningStage]:
    stages_by_source_id = {
        stage.source_id: stage
        for stage in db.scalars(
            select(LearningStage).where(
                LearningStage.content_version_id == content_version_id,
                LearningStage.parameter_status == "approved",
                LearningStage.source_id.in_(anchor_stage_source_ids),
            )
        )
    }
    ordered = [
        stages_by_source_id[source_id]
        for source_id in anchor_stage_source_ids
        if source_id in stages_by_source_id
    ]
    chapter_keys = {
        (stage.chapter_order, stage.chapter)
        for stage in ordered
        if stage.chapter_order is not None
    }
    if (
        len(ordered) != len(anchor_stage_source_ids)
        or len(chapter_keys) != len(anchor_stage_source_ids)
        or any(stage.chapter_order is None for stage in ordered)
    ):
        raise FinalReviewScopeError(
            available_chapters=len(chapter_keys),
            required_chapters=len(anchor_stage_source_ids),
        )
    return sorted(
        ordered,
        key=lambda stage: (
            stage.chapter_order if stage.chapter_order is not None else 10_000,
            stage.stage_order,
            stage.source_id,
        ),
    )


def _load_legacy_final_review(
    db: Session,
    *,
    user_id: str,
    course: Course,
    content_version: ContentVersion,
    course_path_binding_id: str,
    stage_source_ids: tuple[str, ...],
    anchor_stage_source_ids: tuple[str, ...],
) -> FinalReviewRead:
    record = load_learning_record(
        db,
        user_id=user_id,
        course=course,
        content_version=content_version,
        course_path_binding_id=course_path_binding_id,
        stage_source_ids=stage_source_ids,
    )
    records_by_source = {stage.source_id: stage for stage in record.stages}
    anchor_stages = _approved_anchor_stages(
        db,
        content_version_id=content_version.id,
        anchor_stage_source_ids=anchor_stage_source_ids,
    )
    if any(stage.source_id not in records_by_source for stage in anchor_stages):
        raise FinalReviewScopeError(
            available_chapters=sum(
                stage.source_id in records_by_source for stage in anchor_stages
            ),
            required_chapters=len(anchor_stages),
        )

    anchors = [
        FinalReviewAnchorRead(
            stage_source_id=stage.source_id,
            stage_order=stage.stage_order,
            chapter=stage.chapter,
            objective=stage.objective,
            status=records_by_source[stage.source_id].status,
            latest_score=records_by_source[stage.source_id].latest_score,
        )
        for stage in anchor_stages
    ]
    completed_statuses = {"needs_remediation", "exhausted", "passed"}
    completed_stage_count = sum(
        anchor.status in completed_statuses for anchor in anchors
    )
    if completed_stage_count == len(anchors):
        diagnosis_status = "ready"
    elif any(anchor.status == "in_progress" for anchor in anchors):
        diagnosis_status = "in_progress"
    else:
        diagnosis_status = "needs_diagnosis"

    actions = [
        FinalReviewActionRead(
            kind=(
                "resume_diagnosis"
                if anchor.status == "in_progress"
                else "start_diagnosis"
            ),
            title=(
                f"继续{anchor.chapter}诊断"
                if anchor.status == "in_progress"
                else f"开始{anchor.chapter}诊断"
            ),
            reason="先完成这个代表阶段，系统才能用正式证据安排复习。",
            target_url=_stage_url(anchor.stage_source_id, course.id),
            stage_source_id=anchor.stage_source_id,
        )
        for anchor in anchors
        if anchor.status in {"not_started", "in_progress"}
    ]
    if diagnosis_status == "ready":
        actions = _ready_actions(
            course_id=course.id,
            record_tasks=record.next_tasks,
            stages=record.stages,
        )

    return FinalReviewRead(
        course_id=course.id,
        course_title=course.title,
        content_version_id=content_version.id,
        content_version_label=content_version.label,
        diagnosis=FinalReviewDiagnosisRead(
            status=diagnosis_status,
            required_stage_count=len(anchors),
            completed_stage_count=completed_stage_count,
        ),
        anchors=anchors,
        actions=actions[:3],
        algorithm_version="final-review-v1",
    )


def _diagnostic_attempt(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
    course_path_binding_id: str,
) -> StageAttempt | None:
    return db.scalar(
        select(StageAttempt)
        .join(LearningSession, LearningSession.id == StageAttempt.session_id)
        .where(
            StageAttempt.user_id == user_id,
            StageAttempt.content_version_id == content_version_id,
            StageAttempt.course_path_binding_id == course_path_binding_id,
            LearningSession.course_id == course_id,
            LearningSession.course_path_binding_id == course_path_binding_id,
            or_(
                StageAttempt.stage_source_id
                == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                StageAttempt.blueprint_source_id
                == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
                StageAttempt.composition_snapshot["algorithm_version"].as_string()
                == FINAL_REVIEW_V3_ALGORITHM_VERSION,
            ),
        )
        .order_by(StageAttempt.attempt_number.desc(), StageAttempt.id.desc())
        .limit(1)
    )


def _has_persisted_v3_attempt(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
    course_path_binding_id: str,
) -> bool:
    return (
        db.scalar(
            select(StageAttempt.id)
            .join(LearningSession, LearningSession.id == StageAttempt.session_id)
            .where(
                StageAttempt.user_id == user_id,
                StageAttempt.content_version_id == content_version_id,
                StageAttempt.course_path_binding_id == course_path_binding_id,
                LearningSession.course_id == course_id,
                LearningSession.course_path_binding_id == course_path_binding_id,
                or_(
                    StageAttempt.blueprint_source_id
                    == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
                    StageAttempt.composition_snapshot["algorithm_version"].as_string()
                    == FINAL_REVIEW_V3_ALGORITHM_VERSION,
                ),
            )
            .limit(1)
        )
        is not None
    )


def _strict_event_int(value: object) -> int:
    if type(value) is not int:
        raise ValueError
    return value


def _strict_event_score(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError
    score = float(value)
    if not 0 <= score <= 1:
        raise ValueError
    return score


def _diagnostic_scores_by_chapter(
    db: Session,
    *,
    stage_attempt: StageAttempt,
) -> dict[int, float]:
    is_v3 = stage_attempt.blueprint_source_id == FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
    v3_events = list(
        db.scalars(
            select(LearningEvent)
            .where(
                LearningEvent.user_id == stage_attempt.user_id,
                LearningEvent.event_type == "stage_evaluated",
                LearningEvent.payload["stage_attempt_id"].as_string()
                == stage_attempt.id,
            )
            .order_by(LearningEvent.occurred_at, LearningEvent.id)
            .limit(2)
        )
    )
    if is_v3 and len(v3_events) != 1:
        raise FinalReviewEvidenceError("final_review_v3_event_invalid")
    if is_v3:
        v3_event = v3_events[0]
        payload = v3_event.payload.get("final_review_v3_evidence")
        if not isinstance(payload, dict):
            raise FinalReviewEvidenceError("final_review_v3_event_invalid")
        chapters = payload.get("chapters")
        points = payload.get("knowledge_points")
        snapshot = stage_attempt.composition_snapshot
        expected_chapters = (
            snapshot.get("chapter_orders")
            if isinstance(snapshot, dict)
            else None
        )
        if (
            not isinstance(chapters, list)
            or not isinstance(points, list)
            or not isinstance(expected_chapters, list)
            or not chapters
            or not points
            or not all(isinstance(item, int) and item > 0 for item in expected_chapters)
        ):
            raise FinalReviewEvidenceError("final_review_v3_event_invalid")
        try:
            if (
                stage_attempt.evaluation_version != STAGE_EVALUATION_VERSION
                or v3_event.payload.get("evaluation_version")
                != STAGE_EVALUATION_VERSION
                or v3_event.payload.get("stage_source_id")
                != stage_attempt.stage_source_id
            ):
                raise ValueError
            chapter_facts = {
                _strict_event_int(item["chapter_order"]): item
                for item in chapters
                if isinstance(item, dict)
            }
            evidence = load_final_review_v3_evidence(db, stage_attempt=stage_attempt)
            weighted_score = evidence.weighted_average_score
            expected_passed = (
                weighted_score is not None
                and weighted_score >= FINAL_REVIEW_PASS_LINE
            )
            if (
                weighted_score is None
                or _strict_event_score(stage_attempt.score) != weighted_score
                or _strict_event_score(stage_attempt.core_score) != weighted_score
                or type(stage_attempt.passed) is not bool
                or stage_attempt.passed != expected_passed
                or type(v3_event.payload.get("passed")) is not bool
                or v3_event.payload.get("passed") != expected_passed
                or any(
                    type(item) is not int or item < 1
                    for item in expected_chapters
                )
                or len(expected_chapters) != len(set(expected_chapters))
                or len(chapter_facts) != len(chapters)
                or set(chapter_facts) != set(expected_chapters)
                or set(chapter_facts) != set(evidence.chapters)
                or _strict_event_score(payload["weighted_average_score"])
                != evidence.weighted_average_score
                or _strict_event_int(payload["evidence_weight"])
                != evidence.evidence_weight
                or _strict_event_int(payload["evidence_count"])
                != evidence.evidence_count
            ):
                raise ValueError
            for chapter_order, expected_chapter in evidence.chapters.items():
                item = chapter_facts[chapter_order]
                score = _strict_event_score(item["weighted_average_score"])
                if (
                    score != expected_chapter.weighted_average_score
                    or _strict_event_int(item["evidence_weight"])
                    != expected_chapter.evidence_weight
                    or _strict_event_int(item["evidence_count"])
                    != expected_chapter.evidence_count
                    or _strict_event_int(item["error_count"])
                    != expected_chapter.error_count
                ):
                    raise ValueError
            point_facts = {
                str(item["knowledge_point_source_id"]): item
                for item in points
                if isinstance(item, dict)
                and isinstance(item.get("knowledge_point_source_id"), str)
            }
            if (
                len(point_facts) != len(points)
                or set(point_facts) != set(evidence.knowledge_points)
            ):
                raise ValueError
            for point_id, expected_point in evidence.knowledge_points.items():
                item = point_facts[point_id]
                if (
                    _strict_event_int(item["chapter_order"])
                    != expected_point.chapter_order
                    or _strict_event_score(item["weighted_average_score"])
                    != expected_point.weighted_average_score
                    or _strict_event_int(item["evidence_weight"])
                    != expected_point.evidence_weight
                    or _strict_event_int(item["evidence_count"])
                    != expected_point.evidence_count
                    or _strict_event_int(item["error_count"])
                    != expected_point.error_count
                ):
                    raise ValueError
            raw_weakness = v3_event.payload.get("weakness_evidence")
            expected_weakness = [
                {
                    "knowledge_point_source_id": item.knowledge_point_source_id,
                    "weighted_average_score": item.weighted_average_score,
                    "evidence_count": item.evidence_count,
                    "below_weakness_line_count": item.error_count,
                }
                for item in evidence.weak_knowledge_points[:3]
            ]
            if (
                not isinstance(raw_weakness, list)
                or raw_weakness != expected_weakness
                or stage_attempt.weak_knowledge_point_source_ids
                != [
                    item.knowledge_point_source_id
                    for item in evidence.weak_knowledge_points[:3]
                ]
            ):
                raise ValueError
            return {
                chapter_order: _strict_event_score(item["weighted_average_score"])
                for chapter_order, item in chapter_facts.items()
            }
        except (KeyError, TypeError, ValueError) as error:
            raise FinalReviewEvidenceError("final_review_v3_event_invalid") from error
    attempts = list(
        db.scalars(
            select(QuestionAttempt).where(
                QuestionAttempt.stage_attempt_id == stage_attempt.id
            )
        )
    )
    question_ids = [attempt.question_source_id for attempt in attempts]
    chapters_by_question: dict[str, set[int]] = {}
    if question_ids:
        for question_source_id, legacy_chapter_order in db.execute(
            select(Question.source_id, KnowledgePoint.chapter_order)
            .join(
                QuestionKnowledgePoint,
                QuestionKnowledgePoint.question_id == Question.id,
            )
            .join(
                KnowledgePoint,
                KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id,
            )
            .where(
                Question.content_version_id == stage_attempt.content_version_id,
                Question.source_id.in_(question_ids),
                QuestionKnowledgePoint.is_primary.is_(True),
                KnowledgePoint.chapter_order.is_not(None),
            )
        ).tuples():
            if legacy_chapter_order is not None:
                chapters_by_question.setdefault(question_source_id, set()).add(
                    legacy_chapter_order
                )
    scores: dict[int, list[float]] = {}
    for attempt in attempts:
        chapter_orders = chapters_by_question.get(attempt.question_source_id, set())
        if attempt.score is None or len(chapter_orders) != 1:
            continue
        chapter_order = next(iter(chapter_orders))
        scores.setdefault(chapter_order, []).append(attempt.score)
    return {
        chapter_order: round(sum(values) / len(values), 4)
        for chapter_order, values in scores.items()
        if values
    }


def validate_final_review_v3_completed_event(
    db: Session,
    *,
    stage_attempt: StageAttempt,
) -> None:
    if (
        stage_attempt.blueprint_source_id != FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        or stage_attempt.completed_at is None
    ):
        raise FinalReviewEvidenceError("final_review_v3_event_invalid")
    _diagnostic_scores_by_chapter(db, stage_attempt=stage_attempt)


def load_final_review_v3_evidence(
    db: Session,
    *,
    stage_attempt: StageAttempt,
) -> FinalReviewEvidence:
    """Batch-read authoritative V3 attempts and their exact primary mappings."""
    attempts, mappings, type_groups = _load_final_review_v3_evidence_inputs(
        db,
        stage_attempt=stage_attempt,
        allow_pending=False,
    )
    return build_final_review_v3_evidence(
        tuple(
            FinalReviewQuestionEvidence(
                question_source_id=attempt.question_source_id,
                score=attempt.score if attempt.score is not None else 0.0,
                type_group=cast(
                    Literal["objective", "expression", "integrated"],
                    type_groups[attempt.question_source_id],
                ),
                correct=bool(attempt.correct),
            )
            for attempt in attempts
        ),
        mappings,
    )


def final_review_v3_question_source_ids(
    db: Session,
    stage_attempt: StageAttempt,
) -> tuple[str, ...]:
    if stage_attempt.blueprint_source_id != FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID:
        raise FinalReviewEvidenceError("final_review_v3_blueprint_invalid")
    if (
        stage_attempt.stage_source_id != FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        or stage_attempt.path_type != "final_review"
        or stage_attempt.attempt_number != 1
        or not isinstance(stage_attempt.excluded_question_source_ids, list)
        or stage_attempt.excluded_question_source_ids
    ):
        raise FinalReviewEvidenceError("final_review_v3_identity_invalid")

    def strict_ids(value: object) -> tuple[str, ...]:
        if (
            not isinstance(value, list)
            or not value
            or any(
                type(item) is not str or not item or item.strip() != item
                for item in value
            )
            or len(value) != len(set(value))
        ):
            raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")
        return tuple(value)

    question_ids = strict_ids(stage_attempt.question_source_ids)
    snapshot = stage_attempt.composition_snapshot
    if not isinstance(snapshot, dict):
        raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")
    snapshot_ids = strict_ids(snapshot.get("question_source_ids"))
    if snapshot_ids != question_ids:
        raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")
    candidate_identity = snapshot.get("candidate_pool_identity")
    if (
        snapshot.get("algorithm_version") != FINAL_REVIEW_V3_ALGORITHM_VERSION
        or snapshot.get("blueprint_source_id")
        != FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        or type(snapshot.get("random_seed")) is not int
        or snapshot.get("random_seed") != stage_attempt.random_seed
        or not isinstance(candidate_identity, dict)
        or set(candidate_identity)
        != {"content_version_id", "blueprint_source_id", "candidate_pool_sha256"}
        or candidate_identity.get("content_version_id")
        != stage_attempt.content_version_id
        or candidate_identity.get("blueprint_source_id")
        != FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        or not isinstance(candidate_identity.get("candidate_pool_sha256"), str)
        or len(candidate_identity["candidate_pool_sha256"]) != 64
    ):
        raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")

    def strict_counts(value: object) -> dict[str, int]:
        if (
            not isinstance(value, dict)
            or not value
            or any(
                type(key) is not str
                or not key
                or type(count) is not int
                or count < 1
                for key, count in value.items()
            )
        ):
            raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")
        return {str(key): int(count) for key, count in value.items()}

    review_band_counts = strict_counts(snapshot.get("review_band_counts"))
    standardized_type_counts = strict_counts(
        snapshot.get("standardized_type_counts")
    )
    type_group_counts = strict_counts(snapshot.get("type_group_counts"))
    if (
        set(review_band_counts) - {"foundation", "core", "challenge"}
        or sum(review_band_counts.values()) != len(question_ids)
        or sum(standardized_type_counts.values()) != len(question_ids)
        or sum(type_group_counts.values()) != len(question_ids)
    ):
        raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")
    try:
        derived_type_group_counts: dict[str, int] = {}
        for standardized_type, count in standardized_type_counts.items():
            group = final_review_v3_type_group(standardized_type)
            derived_type_group_counts[group] = (
                derived_type_group_counts.get(group, 0) + count
            )
    except FinalReviewCompositionError as error:
        raise FinalReviewEvidenceError(
            "final_review_v3_question_ids_invalid"
        ) from error
    if derived_type_group_counts != type_group_counts:
        raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")
    expected_digest = final_review_v3_composition_digest(
        content_version_identity={
            "blueprint_source_id": str(candidate_identity["blueprint_source_id"]),
            "candidate_pool_sha256": str(candidate_identity["candidate_pool_sha256"]),
        },
        question_source_ids=question_ids,
        random_seed=stage_attempt.random_seed,
        review_band_counts=review_band_counts,
        standardized_type_counts=standardized_type_counts,
        type_group_counts=type_group_counts,
    )
    if snapshot.get("composition_digest") != expected_digest:
        raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")
    persisted_ids = set(
        db.scalars(
            select(Question.source_id)
            .join(
                QuestionGovernance,
                QuestionGovernance.question_id == Question.id,
            )
            .where(
                Question.content_version_id == stage_attempt.content_version_id,
                Question.review_status == "approved",
                Question.source_id.in_(question_ids),
                QuestionGovernance.content_version_id
                == stage_attempt.content_version_id,
            )
        )
    )
    if persisted_ids != set(question_ids):
        raise FinalReviewEvidenceError("final_review_v3_question_ids_invalid")
    return question_ids


def _load_final_review_v3_evidence_inputs(
    db: Session,
    *,
    stage_attempt: StageAttempt,
    allow_pending: bool,
) -> tuple[
    list[QuestionAttempt],
    dict[str, PrimaryQuestionMapping],
    dict[str, str],
]:
    attempts = list(
        db.scalars(
            select(QuestionAttempt)
            .where(QuestionAttempt.stage_attempt_id == stage_attempt.id)
            .order_by(QuestionAttempt.question_source_id)
        )
    )
    stage_owner = db.get(LearningSession, stage_attempt.session_id)
    attempt_sessions = {
        session.id: session
        for session in db.scalars(
            select(LearningSession).where(
                LearningSession.id.in_({attempt.session_id for attempt in attempts})
            )
        )
    }
    if (
        stage_owner is None
        or stage_owner.user_id != stage_attempt.user_id
        or stage_owner.course_id != stage_attempt.course_id
        or stage_owner.content_version_id != stage_attempt.content_version_id
        or any(
            attempt.user_id != stage_attempt.user_id
            or attempt.course_id != stage_attempt.course_id
            or attempt.content_version_id != stage_attempt.content_version_id
            or attempt.stage_source_id != stage_attempt.stage_source_id
            or (attempt_session := attempt_sessions.get(attempt.session_id)) is None
            or attempt_session.user_id != stage_attempt.user_id
            or attempt_session.course_id != stage_attempt.course_id
            or attempt_session.content_version_id != stage_attempt.content_version_id
            or (
                attempt_session.id != stage_owner.id
                and (
                    attempt_session.course_path_binding_id
                    != stage_owner.course_path_binding_id
                    or attempt_session.stage_source_id
                    != stage_attempt.stage_source_id
                )
            )
            for attempt in attempts
        )
    ):
        raise FinalReviewEvidenceError("final_review_v3_evidence_scope_invalid")
    allowed_statuses = (
        FINAL_REVIEW_V3_OPEN_REVIEW_STATUSES
        if allow_pending
        else FINAL_REVIEW_V3_AUTHORITATIVE_REVIEW_STATUSES
    )
    if any(
        attempt.review_status not in allowed_statuses
        for attempt in attempts
    ):
        raise FinalReviewEvidenceError("authoritative_review_status_invalid")
    if any(
        (
            attempt.review_status == "pending_teacher"
            and (attempt.score is not None or attempt.correct is not None)
        )
        or (
            attempt.review_status != "pending_teacher"
            and (attempt.score is None or attempt.correct is None)
        )
        for attempt in attempts
    ):
        raise FinalReviewEvidenceError("authoritative_evidence_incomplete")
    expected_question_ids = final_review_v3_question_source_ids(db, stage_attempt)
    question_ids = [attempt.question_source_id for attempt in attempts]
    if (
        len(question_ids) != len(set(question_ids))
        or (
            set(question_ids) != set(expected_question_ids)
            if not allow_pending
            else not set(question_ids).issubset(expected_question_ids)
        )
    ):
        raise FinalReviewEvidenceError("authoritative_evidence_mismatch")
    if not question_ids:
        return attempts, {}, {}
    mapping_rows = list(
        db.execute(
            select(
                Question.source_id,
                KnowledgePoint.source_id,
                KnowledgePoint.chapter_order,
                QuestionGovernance.standardized_type,
            )
            .join(QuestionGovernance, QuestionGovernance.question_id == Question.id)
            .join(QuestionKnowledgePoint, QuestionKnowledgePoint.question_id == Question.id)
            .join(KnowledgePoint, KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id)
            .where(
                Question.content_version_id == stage_attempt.content_version_id,
                QuestionGovernance.content_version_id == stage_attempt.content_version_id,
                Question.source_id.in_(question_ids),
                QuestionKnowledgePoint.is_primary.is_(True),
                KnowledgePoint.content_version_id == stage_attempt.content_version_id,
                KnowledgePoint.chapter_order.is_not(None),
            )
            .order_by(Question.source_id, KnowledgePoint.source_id)
        ).tuples()
    )
    rows_by_question: dict[str, list[tuple[str, int, str | None]]] = {}
    for source_id, point_id, chapter_order, standardized_type in mapping_rows:
        if chapter_order is not None:
            rows_by_question.setdefault(source_id, []).append(
                (point_id, int(chapter_order), standardized_type)
            )
    mappings: dict[str, PrimaryQuestionMapping] = {}
    type_groups: dict[str, str] = {}
    for question_id in question_ids:
        rows = rows_by_question.get(question_id, [])
        if len(rows) != 1:
            raise FinalReviewEvidenceError("primary_mapping_non_unique")
        point_id, chapter_order, mapped_standardized_type = rows[0]
        mappings[question_id] = PrimaryQuestionMapping(
            question_source_id=question_id,
            knowledge_point_source_id=point_id,
            chapter_order=chapter_order,
        )
        try:
            type_groups[question_id] = final_review_v3_type_group(
                mapped_standardized_type
            )
        except FinalReviewCompositionError as error:
            raise FinalReviewEvidenceError("authoritative_type_group_invalid") from error
    return attempts, mappings, type_groups


def validate_final_review_v3_open_evidence(
    db: Session,
    *,
    stage_attempt: StageAttempt,
) -> frozenset[str]:
    if (
        stage_attempt.blueprint_source_id != FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID
        or stage_attempt.completed_at is not None
    ):
        raise FinalReviewEvidenceError("final_review_v3_open_evidence_invalid")
    attempts, mappings, type_groups = _load_final_review_v3_evidence_inputs(
        db,
        stage_attempt=stage_attempt,
        allow_pending=True,
    )
    authoritative_attempts = tuple(
        attempt for attempt in attempts if attempt.review_status != "pending_teacher"
    )
    build_final_review_v3_evidence(
        tuple(
            FinalReviewQuestionEvidence(
                question_source_id=attempt.question_source_id,
                score=attempt.score if attempt.score is not None else 0.0,
                type_group=cast(
                    Literal["objective", "expression", "integrated"],
                    type_groups[attempt.question_source_id],
                ),
                correct=bool(attempt.correct),
            )
            for attempt in authoritative_attempts
        ),
        {
            attempt.question_source_id: mappings[attempt.question_source_id]
            for attempt in authoritative_attempts
        },
    )
    return frozenset(attempt.review_status for attempt in attempts)


def _final_review_v3_action_routes(
    db: Session,
    *,
    course_id: str,
    content_version_id: str,
) -> dict[str, KnowledgePointActionRoute]:
    rows = list(
        db.execute(
            select(
                KnowledgePoint.source_id,
                KnowledgePoint.chapter_order,
                KnowledgePoint.name,
                LearningStage.source_id,
            )
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
            )
            .join(LearningStage, LearningStage.id == LearningStageKnowledgePoint.stage_id)
            .where(
                KnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.review_status == "approved",
                KnowledgePoint.chapter_order.is_not(None),
                LearningStage.content_version_id == content_version_id,
                LearningStage.parameter_status == "approved",
            )
            .order_by(KnowledgePoint.source_id, LearningStage.stage_order, LearningStage.source_id)
        ).tuples()
    )
    routes: dict[str, KnowledgePointActionRoute] = {}
    for point_id, chapter_order, name, stage_id in rows:
        if point_id in routes or chapter_order is None:
            continue
        chapter_stage_id = f"FINAL-REVIEW-CHAPTER-{chapter_order}"
        target_url = (
            f"/learn/points/{point_id}?"
            + urlencode(
                {
                    "courseId": course_id,
                    "stageId": stage_id,
                    "pathType": "final_review",
                }
            )
        )
        routes[point_id] = KnowledgePointActionRoute(
            knowledge_point_source_id=point_id,
            chapter_order=int(chapter_order),
            title=name,
            target_url=target_url,
            stage_source_id=stage_id,
            lesson_route_id=f"{point_id}:{target_url}",
            chapter_practice_title=f"第{chapter_order}章换题练习",
            chapter_practice_target_url=_stage_url(chapter_stage_id, course_id),
            chapter_practice_stage_source_id=chapter_stage_id,
        )
    return routes


def _v3_ready_actions(
    db: Session,
    *,
    stage_attempt: StageAttempt,
    course_id: str,
    record_tasks: list[LearningNextTaskRead],
) -> list[FinalReviewActionRead]:
    evidence = load_final_review_v3_evidence(db, stage_attempt=stage_attempt)
    candidates = rank_final_review_v3_actions(
        evidence,
        _final_review_v3_action_routes(
            db,
            course_id=course_id,
            content_version_id=stage_attempt.content_version_id,
        ),
        record_tasks,
    )
    return [
        _record_action(candidate.record_task)
        if candidate.kind == "record" and candidate.record_task is not None
        else FinalReviewActionRead(
            kind=(
                "review_weak_point"
                if candidate.kind == "review_weak_point"
                else "prepare_retest"
            ),
            title=candidate.title,
            reason=candidate.reason,
            target_url=candidate.target_url,
            stage_source_id=candidate.stage_source_id,
        )
        for candidate in candidates
    ]


def _load_full_course_final_review(
    db: Session,
    *,
    user_id: str,
    course: Course,
    content_version: ContentVersion,
    course_path_binding_id: str,
    stage_source_ids: tuple[str, ...],
    anchor_stage_source_ids: tuple[str, ...],
    v3: bool = False,
    validate_v3_attempt: Callable[[StageAttempt], object] | None = None,
) -> FinalReviewRead | FinalReviewV3Read:
    record = load_learning_record(
        db,
        user_id=user_id,
        course=course,
        content_version=content_version,
        course_path_binding_id=course_path_binding_id,
        stage_source_ids=stage_source_ids,
    )
    anchor_stages = _approved_anchor_stages(
        db,
        content_version_id=content_version.id,
        anchor_stage_source_ids=anchor_stage_source_ids,
    )
    attempt = _diagnostic_attempt(
        db,
        user_id=user_id,
        course_id=course.id,
        content_version_id=content_version.id,
        course_path_binding_id=course_path_binding_id,
    )
    if v3 and attempt is not None:
        final_review_v3_question_source_ids(db, attempt)
        if validate_v3_attempt is None:
            raise FinalReviewEvidenceError("final_review_v3_snapshot_validator_missing")
        validate_v3_attempt(attempt)
    scores_by_chapter = (
        _diagnostic_scores_by_chapter(db, stage_attempt=attempt)
        if attempt is not None and attempt.completed_at is not None
        else {}
    )
    review_statuses = (
        validate_final_review_v3_open_evidence(db, stage_attempt=attempt)
        if v3 and attempt is not None and attempt.completed_at is None
        else frozenset()
    )
    has_pending_authoritative_review = "pending_teacher" in review_statuses
    if attempt is None:
        diagnosis_status = "needs_diagnosis"
        completed_stage_count = 0
        anchor_status = "not_started"
    elif attempt.completed_at is None:
        diagnosis_status = (
            "awaiting_review"
            if v3 and has_pending_authoritative_review
            else "in_progress"
        )
        completed_stage_count = 0
        anchor_status = "in_progress"
    else:
        diagnosis_status = "ready"
        completed_stage_count = len(anchor_stages)
        anchor_status = "passed"

    anchors: list[FinalReviewAnchorRead] = []
    for stage in anchor_stages:
        if stage.chapter_order is None:
            raise FinalReviewScopeError(
                available_chapters=len(anchors),
                required_chapters=len(anchor_stages),
            )
        anchors.append(
            FinalReviewAnchorRead(
                stage_source_id=stage.source_id,
                stage_order=stage.stage_order,
                chapter=stage.chapter,
                objective=stage.objective,
                status=(
                    "passed"
                    if scores_by_chapter.get(stage.chapter_order, 0)
                    >= FINAL_REVIEW_PASS_LINE
                    else "needs_remediation"
                )
                if diagnosis_status == "ready"
                else anchor_status,
                latest_score=scores_by_chapter.get(stage.chapter_order),
            )
        )
    if diagnosis_status == "ready":
        actions = (
            _v3_ready_actions(
                db,
                stage_attempt=attempt,
                course_id=course.id,
                record_tasks=record.next_tasks,
            )
            if v3 and attempt is not None
            else _ready_actions(
                course_id=course.id,
                record_tasks=record.next_tasks,
                stages=record.stages,
            )
        )
    elif diagnosis_status == "awaiting_review":
        actions = []
    else:
        action_kind = (
            "resume_diagnosis"
            if diagnosis_status == "in_progress"
            else "start_diagnosis"
        )
        actions = [
            FinalReviewActionRead(
                kind=action_kind,
                title=(
                    "继续全课程综合诊断"
                    if action_kind == "resume_diagnosis"
                    else "开始全课程综合诊断"
                ),
                reason=(
                    "全课程综合诊断共 24 题，覆盖 8 章、每章 3 题，"
                    "覆盖选择题、判断题、填空题、名词解释题、简答题、综合题，"
                    "预计 50 分钟; 完成后再按正式证据安排复习。"
                    if v3
                    else "全课程综合诊断:每章按「选择题 > 综合题 > 简答题」抽题，"
                    f"目标每章约 {FINAL_REVIEW_QUESTIONS_PER_CHAPTER} 题"
                    "(综合题不足时该章适减)，完成后再按正式证据安排复习。"
                ),
                target_url=f"/learn/final?{urlencode({'courseId': course.id})}",
                stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            )
        ]
    result = {
        "course_id": course.id,
        "course_title": course.title,
        "content_version_id": content_version.id,
        "content_version_label": content_version.label,
        "diagnosis": {
            "status": diagnosis_status,
            "required_stage_count": len(anchor_stages),
            "completed_stage_count": completed_stage_count,
        },
        "anchors": anchors,
        "actions": actions[:3],
        "algorithm_version": (
            FINAL_REVIEW_V3_ALGORITHM_VERSION if v3 else FINAL_REVIEW_ALGORITHM_VERSION
        ),
    }
    if v3:
        return FinalReviewV3Read.model_validate(
            {
                **result,
                "diagnostic_question_count": sum(FINAL_REVIEW_V3_TYPE_GROUP_TARGETS.values()),
                "estimated_minutes": 50,
            }
        )
    return FinalReviewRead.model_validate(result)


def load_final_review(
    db: Session,
    *,
    user_id: str,
    course: Course,
    content_version: ContentVersion,
    course_path_binding_id: str,
    stage_source_ids: tuple[str, ...],
    anchor_stage_source_ids: tuple[str, ...],
    validate_v3_attempt: Callable[[StageAttempt], object],
) -> FinalReviewRead | FinalReviewV3Read:
    current_governance_enables_v3 = final_review_v3_enabled(
        db,
        content_version_id=content_version.id,
    )
    persisted_attempt_claims_v3 = _has_persisted_v3_attempt(
        db,
        user_id=user_id,
        course_id=course.id,
        content_version_id=content_version.id,
        course_path_binding_id=course_path_binding_id,
    )
    if persisted_attempt_claims_v3 and not current_governance_enables_v3:
        raise FinalReviewV3GovernanceError()
    if current_governance_enables_v3 or persisted_attempt_claims_v3:
        review = _load_full_course_final_review(
            db,
            user_id=user_id,
            course=course,
            content_version=content_version,
            course_path_binding_id=course_path_binding_id,
            stage_source_ids=stage_source_ids,
            anchor_stage_source_ids=anchor_stage_source_ids,
            v3=True,
            validate_v3_attempt=validate_v3_attempt,
        )
        return review
    if len(anchor_stage_source_ids) == 2:
        return _load_legacy_final_review(
            db,
            user_id=user_id,
            course=course,
            content_version=content_version,
            course_path_binding_id=course_path_binding_id,
            stage_source_ids=stage_source_ids,
            anchor_stage_source_ids=anchor_stage_source_ids,
        )
    return _load_full_course_final_review(
        db,
        user_id=user_id,
        course=course,
        content_version=content_version,
        course_path_binding_id=course_path_binding_id,
        stage_source_ids=stage_source_ids,
        anchor_stage_source_ids=anchor_stage_source_ids,
    )
