from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import and_, func, or_, select, text, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.access import acquire_learning_path_authority_lock
from os_agent_system.modules.content.models import (
    Course,
    CoursePathContentBinding,
    Question,
    QuestionGovernance,
    Rubric,
)
from os_agent_system.modules.learning.domain import MASTERY_ALGORITHM_VERSION, update_mastery
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
)
from os_agent_system.modules.learning.grading import (
    RUBRIC_GRADING_PROMPT_VERSION,
    rubric_grading_input_hash,
)
from os_agent_system.modules.learning.inheritance_rechecks import (
    complete_rechecks_for_authoritative_attempt,
)
from os_agent_system.modules.learning.models import (
    LearningSession,
    MasteryState,
    QuestionAttempt,
    QuestionGradingReviewDecision,
    StageAttempt,
    WrongBookEntry,
)
from os_agent_system.modules.learning.review_schedules import (
    apply_review_schedule_for_attempt,
)
from os_agent_system.modules.learning.session_path import resolve_session_path_type


class QuestionGradingReviewError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _grading_session_path_type(
    db: Session,
    learning_session: LearningSession,
) -> str:
    stage_source_id = learning_session.stage_source_id
    if (
        stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        or (
            stage_source_id is not None
            and stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX)
        )
    ):
        return "final_review"
    return resolve_session_path_type(db, learning_session)


def _requires_approved_rubric(
    db: Session,
    *,
    content_version_id: str,
    question: Question,
) -> bool:
    governance = db.scalar(
        select(QuestionGovernance).where(
            QuestionGovernance.content_version_id == content_version_id,
            QuestionGovernance.question_id == question.id,
        )
    )
    return governance is not None and governance.review_difficulty_band is not None


def _require_question_grading_review_scope(
    db: Session,
    *,
    course_id: str,
    learning_session: LearningSession | None,
    stage_attempt: StageAttempt | None,
    attempt_owner: LearningSession | None,
    attempt: QuestionAttempt,
) -> None:
    if (
        learning_session is None
        or stage_attempt is None
        or attempt_owner is None
        or learning_session.course_id != course_id
        or stage_attempt.user_id != learning_session.user_id
        or stage_attempt.course_id != course_id
        or stage_attempt.content_version_id != learning_session.content_version_id
        or stage_attempt.course_path_binding_id
        != learning_session.course_path_binding_id
        or attempt_owner.user_id != learning_session.user_id
        or attempt_owner.course_id != learning_session.course_id
        or attempt_owner.content_version_id != learning_session.content_version_id
        or attempt_owner.course_path_binding_id
        != learning_session.course_path_binding_id
        or (
            stage_attempt.session_id != learning_session.id
            and learning_session.stage_source_id != stage_attempt.stage_source_id
        )
        or _grading_session_path_type(db, learning_session)
        != stage_attempt.path_type
        or _grading_session_path_type(db, attempt_owner) != stage_attempt.path_type
        or attempt.session_id != learning_session.id
        or attempt.stage_attempt_id != stage_attempt.id
        or attempt.user_id != learning_session.user_id
        or attempt.course_id != course_id
        or attempt.content_version_id != learning_session.content_version_id
        or attempt.stage_source_id != stage_attempt.stage_source_id
    ):
        raise QuestionGradingReviewError("question_grading_review_not_found")


def lock_learning_evidence_scope(
    db: Session,
    *,
    user_id: str,
    course_id: str,
) -> None:
    """Serialize the user/course evidence writes shared by both authorities."""
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return
    db.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtextextended(:learning_evidence_key, 0)"
            ")"
        ),
        {"learning_evidence_key": f"{user_id}:{course_id}"},
    )


def _lock_grading_learning_session(
    db: Session,
    *,
    session_id: str,
) -> LearningSession | None:
    return db.scalar(
        select(LearningSession)
        .where(LearningSession.id == session_id)
        .with_for_update()
    )


@dataclass(frozen=True)
class PendingQuestionGradingReview:
    question_attempt_id: str
    course_id: str
    stage_attempt_id: str
    content_version_id: str
    stage_source_id: str | None
    question_source_id: str
    prompt: str
    response: Any
    rubric_points: Any
    provisional_score: float
    feedback_codes: tuple[str, ...]
    scoring_version: str


@dataclass(frozen=True)
class PendingQuestionGradingReviewPage:
    items: list[PendingQuestionGradingReview]
    next_cursor: str | None


@dataclass(frozen=True)
class QuestionGradingReviewResolution:
    attempt: QuestionAttempt
    learning_session: LearningSession
    mastery_records: list[MasteryState]
    replayed: bool


def _provisional_score(attempt: QuestionAttempt) -> float:
    value = attempt.scoring_evidence.get("provisional_score")
    if not isinstance(value, (int, float)) or not 0 <= float(value) <= 1:
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    return float(value)


def _feedback_codes(attempt: QuestionAttempt) -> tuple[str, ...]:
    value = attempt.scoring_evidence.get("feedback_codes", [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    return tuple(value)


def _rubric_id(attempt: QuestionAttempt) -> str:
    value = attempt.scoring_evidence.get("rubric_id")
    if not isinstance(value, str) or not value:
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    return value


def _grading_snapshot(attempt: QuestionAttempt) -> dict[str, Any]:
    value = attempt.scoring_evidence.get("grading_snapshot")
    if not isinstance(value, dict) or set(value) != {"question", "rubric", "response"}:
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    question = value["question"]
    rubric = value["rubric"]
    if (
        not isinstance(question, dict)
        or set(question) != {"id", "prompt", "question_type", "standard_answer"}
        or not all(isinstance(question[field], str) for field in question)
        or not isinstance(rubric, dict)
        or set(rubric)
        != {
            "id",
            "total_points",
            "scoring_points",
            "key_terms",
            "unacceptable_errors",
            "auto_scoring_advice",
            "review_status",
        }
        or not isinstance(rubric["id"], str)
        or isinstance(rubric["total_points"], bool)
        or not isinstance(rubric["total_points"], (int, float))
        or not isinstance(rubric["review_status"], str)
        or not isinstance(rubric["auto_scoring_advice"], (str, type(None)))
        or value["response"] != attempt.response
    ):
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    return value


def _require_current_grading_evidence(
    db: Session,
    *,
    attempt: QuestionAttempt,
    lock_interaction: bool,
    question: Question | None = None,
    rubrics: list[Rubric] | None = None,
) -> tuple[Question, Rubric]:
    snapshot = _grading_snapshot(attempt)
    question_snapshot = snapshot["question"]
    rubric_snapshot = snapshot["rubric"]
    input_hash = attempt.scoring_evidence.get("input_hash")
    interaction_id = attempt.scoring_evidence.get("ai_interaction_id")
    if not isinstance(input_hash, str) or not isinstance(interaction_id, str):
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    question = question or db.scalar(
        select(Question).where(
            Question.content_version_id == attempt.content_version_id,
            Question.source_id == attempt.question_source_id,
        )
    )
    if question is None or question_snapshot != {
        "id": question.id,
        "prompt": question.prompt,
        "question_type": question.question_type,
        "standard_answer": question.standard_answer or "",
    }:
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    rubrics = rubrics if rubrics is not None else list(
        db.scalars(
            select(Rubric).where(
                Rubric.content_version_id == attempt.content_version_id,
                Rubric.question_id == question.id,
            )
        )
    )
    if (
        len(rubrics) != 1
        or (
            _requires_approved_rubric(
                db,
                content_version_id=attempt.content_version_id,
                question=question,
            )
            and rubrics[0].review_status != "approved"
        )
        or rubrics[0].total_points <= 0
        or not rubrics[0].scoring_points
    ):
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    rubric = rubrics[0]
    if rubric_snapshot != {
        "id": rubric.id,
        "total_points": float(rubric.total_points),
        "scoring_points": rubric.scoring_points,
        "key_terms": rubric.key_terms,
        "unacceptable_errors": rubric.unacceptable_errors,
        "auto_scoring_advice": rubric.auto_scoring_advice,
        "review_status": rubric.review_status,
    }:
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    if input_hash != rubric_grading_input_hash(
        question_prompt=question_snapshot["prompt"],
        question_type=question_snapshot["question_type"],
        standard_answer=question_snapshot["standard_answer"],
        response=snapshot["response"],
        total_points=float(rubric_snapshot["total_points"]),
        scoring_points=rubric_snapshot["scoring_points"],
        key_terms=rubric_snapshot["key_terms"],
        unacceptable_errors=rubric_snapshot["unacceptable_errors"],
        auto_scoring_advice=rubric_snapshot["auto_scoring_advice"],
    ):
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    interaction_query = select(AiInteraction).where(AiInteraction.id == interaction_id)
    if lock_interaction:
        interaction_query = interaction_query.with_for_update()
    interaction = db.scalar(interaction_query)
    interaction_session = db.get(LearningSession, attempt.session_id)
    provisional_score = _provisional_score(attempt)
    feedback_codes = _feedback_codes(attempt)
    model_review_required = attempt.scoring_evidence.get("model_review_required")
    if (
        interaction is None
        or attempt.scoring_method != "model_pending_teacher"
        or attempt.scoring_evidence.get("authority") != "model_pending_teacher"
        or model_review_required is not True
        or interaction.user_id != attempt.user_id
        or interaction.session_id != attempt.session_id
        or interaction.content_version_id != attempt.content_version_id
        or interaction.course_id != attempt.course_id
        or interaction_session is None
        or interaction.course_path_binding_id
        != interaction_session.course_path_binding_id
        or interaction.path_type != _grading_session_path_type(db, interaction_session)
        or interaction.purpose != "short_answer_grading"
        or interaction.prompt_version != RUBRIC_GRADING_PROMPT_VERSION
        or interaction.input_hash != input_hash
        or interaction.review_status != "pending_teacher"
        or interaction.structured_output
        != {
            "score": provisional_score,
            "review_required": model_review_required,
            "feedback_codes": list(feedback_codes),
        }
    ):
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    return question, rubric


def count_pending_question_grading_reviews_by_course(
    db: Session,
    *,
    course_ids: list[str],
) -> dict[str, int]:
    if not course_ids:
        return {}
    rows = db.execute(
        select(QuestionAttempt.course_id, func.count(QuestionAttempt.id))
        .join(LearningSession, LearningSession.id == QuestionAttempt.session_id)
        .join(StageAttempt, StageAttempt.id == QuestionAttempt.stage_attempt_id)
        .join(
            CoursePathContentBinding,
            CoursePathContentBinding.id == LearningSession.course_path_binding_id,
        )
        .join(Course, Course.id == QuestionAttempt.course_id)
        .where(
            QuestionAttempt.course_id.in_(course_ids),
            QuestionAttempt.review_status == "pending_teacher",
            StageAttempt.course_path_binding_id
            == LearningSession.course_path_binding_id,
            LearningSession.course_id == QuestionAttempt.course_id,
            LearningSession.content_version_id == QuestionAttempt.content_version_id,
            CoursePathContentBinding.course_id == QuestionAttempt.course_id,
            CoursePathContentBinding.content_version_id
            == LearningSession.content_version_id,
            CoursePathContentBinding.status.in_(("active", "draft")),
            or_(
                CoursePathContentBinding.path_type == "exam_408",
                and_(
                    CoursePathContentBinding.path_type == "course_current",
                    or_(
                        CoursePathContentBinding.status == "draft",
                        Course.current_content_version_id
                        == CoursePathContentBinding.content_version_id,
                    ),
                ),
            ),
        )
        .group_by(QuestionAttempt.course_id)
    ).all()
    return {str(course_id): int(count) for course_id, count in rows}


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _encode_pending_cursor(
    *,
    course_id: str,
    attempted_at: datetime,
    question_attempt_id: str,
) -> str:
    payload = json.dumps(
        {
            "course_id": course_id,
            "attempted_at": _as_utc(attempted_at).isoformat(),
            "question_attempt_id": question_attempt_id,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def _decode_pending_cursor(
    cursor: str,
    *,
    course_id: str,
) -> tuple[datetime, str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(
            base64.b64decode(
                padded.encode("ascii"), altchars=b"-_", validate=True
            ).decode("utf-8")
        )
        if (
            not isinstance(payload, dict)
            or set(payload) != {"course_id", "attempted_at", "question_attempt_id"}
            or payload["course_id"] != course_id
            or not isinstance(payload["attempted_at"], str)
            or not isinstance(payload["question_attempt_id"], str)
            or not payload["question_attempt_id"]
        ):
            raise ValueError
        attempted_at = datetime.fromisoformat(payload["attempted_at"])
        if attempted_at.tzinfo is None or attempted_at.utcoffset() is None:
            raise ValueError
    except (ValueError, TypeError, UnicodeDecodeError, binascii.Error, json.JSONDecodeError):
        raise QuestionGradingReviewError("question_grading_review_cursor_invalid") from None
    return _as_utc(attempted_at), payload["question_attempt_id"]


def load_pending_question_grading_reviews(
    db: Session,
    *,
    course_id: str,
    limit: int,
    cursor: str | None,
) -> PendingQuestionGradingReviewPage:
    if not 1 <= limit <= 100:
        raise QuestionGradingReviewError("question_grading_review_page_invalid")
    query = (
        select(QuestionAttempt)
        .join(LearningSession, LearningSession.id == QuestionAttempt.session_id)
        .join(StageAttempt, StageAttempt.id == QuestionAttempt.stage_attempt_id)
        .join(
            CoursePathContentBinding,
            CoursePathContentBinding.id == LearningSession.course_path_binding_id,
        )
        .join(Course, Course.id == QuestionAttempt.course_id)
        .where(
            QuestionAttempt.course_id == course_id,
            QuestionAttempt.review_status == "pending_teacher",
            or_(
                and_(
                    LearningSession.course_id != QuestionAttempt.course_id,
                ),
                and_(
                    LearningSession.content_version_id
                    == QuestionAttempt.content_version_id,
                    StageAttempt.course_path_binding_id
                    == LearningSession.course_path_binding_id,
                    CoursePathContentBinding.course_id == QuestionAttempt.course_id,
                    CoursePathContentBinding.content_version_id
                    == LearningSession.content_version_id,
                    CoursePathContentBinding.status.in_(("active", "draft")),
                    or_(
                        CoursePathContentBinding.path_type == "exam_408",
                        and_(
                            CoursePathContentBinding.path_type == "course_current",
                            or_(
                                CoursePathContentBinding.status == "draft",
                                Course.current_content_version_id
                                == CoursePathContentBinding.content_version_id,
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    if cursor is not None:
        attempted_at, question_attempt_id = _decode_pending_cursor(
            cursor,
            course_id=course_id,
        )
        query = query.where(
            or_(
                QuestionAttempt.attempted_at > attempted_at,
                and_(
                    QuestionAttempt.attempted_at == attempted_at,
                    QuestionAttempt.id > question_attempt_id,
                ),
            )
        )
    query = query.order_by(QuestionAttempt.attempted_at, QuestionAttempt.id)
    attempts = list(db.scalars(query.limit(limit + 1)))
    page_attempts = attempts[:limit]
    question_keys = {
        (attempt.content_version_id, attempt.question_source_id)
        for attempt in page_attempts
    }
    questions = {
        (question.content_version_id, question.source_id): question
        for question in db.scalars(
            select(Question).where(
                tuple_(Question.content_version_id, Question.source_id).in_(question_keys)
            )
        )
    } if question_keys else {}
    question_ids = {question.id for question in questions.values()}
    rubrics_by_question: dict[tuple[str, str], list[Rubric]] = {}
    if question_ids:
        for rubric in db.scalars(
            select(Rubric).where(Rubric.question_id.in_(question_ids))
        ):
            rubrics_by_question.setdefault(
                (rubric.content_version_id, rubric.question_id), []
            ).append(rubric)
    result: list[PendingQuestionGradingReview] = []
    for attempt in page_attempts:
        learning_session = db.get(LearningSession, attempt.session_id)
        stage_attempt = db.get(StageAttempt, attempt.stage_attempt_id)
        attempt_owner = (
            db.get(LearningSession, stage_attempt.session_id)
            if stage_attempt is not None
            else None
        )
        _require_question_grading_review_scope(
            db,
            course_id=course_id,
            learning_session=learning_session,
            stage_attempt=stage_attempt,
            attempt_owner=attempt_owner,
            attempt=attempt,
        )
        question = questions.get((attempt.content_version_id, attempt.question_source_id))
        question, rubric = _require_current_grading_evidence(
            db,
            attempt=attempt,
            lock_interaction=False,
            question=question,
            rubrics=(
                rubrics_by_question.get((attempt.content_version_id, question.id), [])
                if question is not None
                else []
            ),
        )
        result.append(
            PendingQuestionGradingReview(
                question_attempt_id=attempt.id,
                course_id=attempt.course_id,
                stage_attempt_id=attempt.stage_attempt_id,
                content_version_id=attempt.content_version_id,
                stage_source_id=attempt.stage_source_id,
                question_source_id=attempt.question_source_id,
                prompt=question.prompt,
                response=attempt.response,
                rubric_points=rubric.scoring_points,
                provisional_score=_provisional_score(attempt),
                feedback_codes=_feedback_codes(attempt),
                scoring_version=attempt.scoring_version,
            )
        )
    return PendingQuestionGradingReviewPage(
        items=result,
        next_cursor=(
            _encode_pending_cursor(
                course_id=course_id,
                attempted_at=page_attempts[-1].attempted_at,
                question_attempt_id=page_attempts[-1].id,
            )
            if len(attempts) > limit
            else None
        ),
    )


def load_question_grading_review_course(
    db: Session,
    *,
    question_attempt_id: str,
) -> str | None:
    return db.scalar(
        select(QuestionAttempt.course_id).where(QuestionAttempt.id == question_attempt_id)
    )


def apply_authoritative_question_score(
    db: Session,
    *,
    learning_session: LearningSession,
    attempt: QuestionAttempt,
    performance: float,
    wrong_answer_reason: str,
) -> list[MasteryState]:
    stage_attempt = db.get(StageAttempt, attempt.stage_attempt_id)
    if (
        stage_attempt is not None
        and stage_attempt.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        and stage_attempt.completed_at is None
    ):
        return []
    mastery_rows = {
        row.knowledge_point_source_id: row
        for row in db.scalars(
            select(MasteryState)
            .where(
                MasteryState.user_id == learning_session.user_id,
                MasteryState.course_id == learning_session.course_id,
                MasteryState.content_version_id == learning_session.content_version_id,
                MasteryState.course_path_binding_id
                == learning_session.course_path_binding_id,
                MasteryState.knowledge_point_source_id.in_(
                    attempt.knowledge_point_source_ids
                ),
            )
            .with_for_update()
        )
    }
    mastery_records: list[MasteryState] = []
    for knowledge_point_id in attempt.knowledge_point_source_ids:
        mastery = mastery_rows.get(knowledge_point_id)
        if mastery is None:
            mastery = MasteryState(
                user_id=learning_session.user_id,
                course_id=learning_session.course_id,
                content_version_id=learning_session.content_version_id,
                course_path_binding_id=learning_session.course_path_binding_id,
                knowledge_point_source_id=knowledge_point_id,
                mastery=0.0,
                evidence_count=0,
            )
            db.add(mastery)
        mastery.mastery = update_mastery(
            mastery.mastery, performance, attempt.confidence
        )
        mastery.evidence_count += 1
        mastery.algorithm_version = MASTERY_ALGORITHM_VERSION
        mastery.last_attempt_id = attempt.id
        mastery_records.append(mastery)

    apply_review_schedule_for_attempt(db, attempt=attempt, performance=performance)
    if performance < 0.6:
        wrong_entry = db.scalar(
            select(WrongBookEntry)
            .where(
                WrongBookEntry.user_id == learning_session.user_id,
                WrongBookEntry.course_id == learning_session.course_id,
                WrongBookEntry.content_version_id == learning_session.content_version_id,
                WrongBookEntry.course_path_binding_id
                == learning_session.course_path_binding_id,
                WrongBookEntry.question_source_id == attempt.question_source_id,
            )
            .with_for_update()
        )
        if wrong_entry is None:
            wrong_entry = WrongBookEntry(
                user_id=learning_session.user_id,
                course_id=learning_session.course_id,
                content_version_id=learning_session.content_version_id,
                course_path_binding_id=learning_session.course_path_binding_id,
                question_source_id=attempt.question_source_id,
                knowledge_point_source_ids=attempt.knowledge_point_source_ids,
                last_attempt_id=attempt.id,
                last_error_reason=wrong_answer_reason,
            )
            db.add(wrong_entry)
        else:
            wrong_entry.error_count += 1
            wrong_entry.last_attempt_id = attempt.id
            wrong_entry.last_error_reason = wrong_answer_reason
            wrong_entry.status = "open"
    return mastery_records


def resolve_question_grading_review(
    db: Session,
    *,
    question_attempt_id: str,
    course_id: str,
    teacher_user_id: str,
    decision: Literal["approve_score", "override_score"],
    final_score: float,
    reason: str,
    request_id: str,
) -> QuestionGradingReviewResolution:
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise QuestionGradingReviewError("question_grading_review_reason_required")
    if not 0 <= final_score <= 1:
        raise QuestionGradingReviewError("question_grading_review_score_invalid")

    identity = db.execute(
        select(
            QuestionAttempt.session_id,
            QuestionAttempt.stage_attempt_id,
            QuestionAttempt.course_id,
        ).where(QuestionAttempt.id == question_attempt_id)
    ).one_or_none()
    if identity is None or identity.course_id != course_id:
        raise QuestionGradingReviewError("question_grading_review_not_found")
    acquire_learning_path_authority_lock(
        db,
        course_id=course_id,
        path_type="course_current",
    )
    learning_session = _lock_grading_learning_session(
        db,
        session_id=identity.session_id,
    )
    if learning_session is None or learning_session.course_id != course_id:
        raise QuestionGradingReviewError("question_grading_review_not_found")
    lock_learning_evidence_scope(
        db,
        user_id=learning_session.user_id,
        course_id=learning_session.course_id,
    )
    stage_attempt = db.scalar(
        select(StageAttempt)
        .where(StageAttempt.id == identity.stage_attempt_id)
        .with_for_update()
    )
    attempt_owner = (
        db.get(LearningSession, stage_attempt.session_id)
        if stage_attempt is not None
        else None
    )
    attempt = db.scalar(
        select(QuestionAttempt)
        .where(QuestionAttempt.id == question_attempt_id)
        .with_for_update()
    )
    if attempt is None:
        raise QuestionGradingReviewError("question_grading_review_not_found")
    _require_question_grading_review_scope(
        db,
        course_id=course_id,
        learning_session=learning_session,
        stage_attempt=stage_attempt,
        attempt_owner=attempt_owner,
        attempt=attempt,
    )
    if (
        learning_session.course_path_binding_id is None
        or stage_attempt is None
        or stage_attempt.course_path_binding_id
        != learning_session.course_path_binding_id
        or db.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.id
                == learning_session.course_path_binding_id,
                CoursePathContentBinding.course_id == course_id,
                CoursePathContentBinding.content_version_id
                == learning_session.content_version_id,
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status.in_(("active", "draft")),
                or_(
                    CoursePathContentBinding.status == "draft",
                    Course.current_content_version_id
                    == CoursePathContentBinding.content_version_id,
                ),
            )
        )
        is None
    ):
        raise QuestionGradingReviewError("content_generation_changed")
    provisional_score = _provisional_score(attempt)
    if decision == "approve_score" and final_score != provisional_score:
        raise QuestionGradingReviewError("question_grading_review_approve_score_mismatch")

    request_match = db.scalar(
        select(QuestionGradingReviewDecision)
        .where(
            QuestionGradingReviewDecision.teacher_user_id == teacher_user_id,
            QuestionGradingReviewDecision.request_id == request_id,
        )
        .with_for_update()
    )
    attempt_match = db.scalar(
        select(QuestionGradingReviewDecision)
        .where(QuestionGradingReviewDecision.question_attempt_id == attempt.id)
        .with_for_update()
    )
    if request_match is not None:
        if (
            request_match.question_attempt_id == attempt.id
            and request_match.decision == decision
            and request_match.final_score == final_score
            and request_match.reason == normalized_reason
        ):
            return QuestionGradingReviewResolution(
                attempt=attempt,
                learning_session=learning_session,
                mastery_records=[],
                replayed=True,
            )
        raise QuestionGradingReviewError("question_grading_review_request_conflict")
    if attempt_match is not None:
        raise QuestionGradingReviewError("question_grading_review_already_resolved")
    if attempt.review_status != "pending_teacher":
        raise QuestionGradingReviewError("question_grading_review_not_pending")
    _require_current_grading_evidence(
        db,
        attempt=attempt,
        lock_interaction=True,
    )

    review_decision = QuestionGradingReviewDecision(
        question_attempt_id=attempt.id,
        course_id=course_id,
        teacher_user_id=teacher_user_id,
        decision=decision,
        provisional_score=provisional_score,
        final_score=final_score,
        reason=normalized_reason,
        request_id=request_id,
    )
    try:
        with db.begin_nested():
            db.add(review_decision)
            db.flush()
    except IntegrityError:
        request_match = db.scalar(
            select(QuestionGradingReviewDecision).where(
                QuestionGradingReviewDecision.teacher_user_id == teacher_user_id,
                QuestionGradingReviewDecision.request_id == request_id,
            )
        )
        if (
            request_match is not None
            and request_match.question_attempt_id == attempt.id
            and request_match.decision == decision
            and request_match.final_score == final_score
            and request_match.reason == normalized_reason
        ):
            db.refresh(attempt)
            db.refresh(learning_session)
            return QuestionGradingReviewResolution(
                attempt=attempt,
                learning_session=learning_session,
                mastery_records=[],
                replayed=True,
            )
        raise QuestionGradingReviewError("question_grading_review_conflict") from None

    evidence = dict(attempt.scoring_evidence)
    evidence.update(
        {
            "authority": (
                "teacher_approved"
                if decision == "approve_score"
                else "teacher_overridden"
            ),
            "teacher_decision_id": review_decision.id,
            "teacher_user_id": teacher_user_id,
            "teacher_reason": normalized_reason,
            "authoritative_score": final_score,
        }
    )
    attempt.score = final_score
    attempt.correct = final_score >= 0.6
    attempt.scoring_method = (
        "teacher_approved_model_score"
        if decision == "approve_score"
        else "teacher_overridden_score"
    )
    attempt.review_status = (
        "teacher_approved" if decision == "approve_score" else "teacher_overridden"
    )
    attempt.scoring_evidence = evidence
    interaction_id = evidence["ai_interaction_id"]
    interaction = db.scalar(
        select(AiInteraction).where(AiInteraction.id == interaction_id).with_for_update()
    )
    if interaction is None:
        raise QuestionGradingReviewError("question_grading_review_evidence_invalid")
    interaction.review_status = attempt.review_status
    mastery_records = apply_authoritative_question_score(
        db,
        learning_session=learning_session,
        attempt=attempt,
        performance=final_score,
        wrong_answer_reason="teacher_authoritative_score_below_threshold",
    )
    reviewed_stage = db.get(StageAttempt, attempt.stage_attempt_id)
    if reviewed_stage is None or not (
        reviewed_stage.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID
        and reviewed_stage.completed_at is None
    ):
        complete_rechecks_for_authoritative_attempt(db, attempt=attempt)
    return QuestionGradingReviewResolution(
        attempt=attempt,
        learning_session=learning_session,
        mastery_records=mastery_records,
        replayed=False,
    )
