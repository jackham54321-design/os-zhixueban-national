"""Non-graded lesson practice. Never writes formal attempts or mastery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from os_agent_system.modules.content.checkpoint_contract import numeric_checkpoint_definition
from os_agent_system.modules.content.models import TeachingContentBlock
from os_agent_system.modules.learning.models import LearningEvent


class CheckpointContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: str = Field(min_length=1, max_length=36)
    content_version_id: str = Field(min_length=1, max_length=36)
    course_path_binding_id: str = Field(min_length=1, max_length=36)
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner"
    stage_source_id: str = Field(min_length=1, max_length=64)
    knowledge_point_source_id: str = Field(min_length=1, max_length=64)


class CheckpointAttemptCreate(CheckpointContext):
    client_event_id: str = Field(pattern=r"^checkpoint:[0-9a-f-]{36}$")
    block_source_id: str = Field(min_length=1, max_length=64)
    selected: str = Field(default="", max_length=32)
    reflection: str = Field(default="", max_length=3000)
    hints_used: int = Field(default=0, ge=0, le=20, strict=True)
    explanation_viewed: bool = Field(default=False, strict=True)


class CheckpointAttemptRead(BaseModel):
    event_id: str
    block_source_id: str
    selected: str
    reflection: str
    correct: bool | None
    independent: bool
    delayed_review_passed: bool
    practice_role: str
    hints_used: int
    explanation_viewed: bool
    submitted_at: datetime
    incorrect_fields: list[str] = Field(default_factory=list)
    question_fingerprint: str | None = None


class CheckpointHistoryItem(BaseModel):
    content_version_id: str
    result: CheckpointAttemptRead


class CheckpointProgressRead(BaseModel):
    attempts: list[CheckpointAttemptRead]
    completed_count: int
    independent_transfer_count: int
    delayed_review_count: int
    review_available_at: datetime | None
    history: list[CheckpointHistoryItem] = Field(default_factory=list)
    history_total: int = 0
    history_incomplete: bool = False
    seen_question_fingerprints: list[str] = Field(default_factory=list)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def checkpoint_query(user_id: str, context: CheckpointContext) -> Select[tuple[LearningEvent]]:
    return select(LearningEvent).where(
        LearningEvent.user_id == user_id,
        LearningEvent.event_type == "checkpoint_attempted",
        LearningEvent.payload["course_id"].as_string() == context.course_id,
        LearningEvent.payload["content_version_id"].as_string() == context.content_version_id,
        LearningEvent.payload["knowledge_point_source_id"].as_string()
        == context.knowledge_point_source_id,
        LearningEvent.payload["path_type"].as_string() == context.path_type,
        LearningEvent.payload["course_path_binding_id"].as_string()
        == context.course_path_binding_id,
    )


@dataclass(frozen=True)
class CheckpointFact:
    course_id: str
    version_id: str
    binding_id: str
    point_id: str
    path_type: str
    block_id: str
    latest_event_id: str
    latest_correct: bool | None
    transfer_passed: bool
    independent_transfer: bool
    delayed_passed: bool
    first_at: datetime


def load_checkpoint_facts(
    db: Session,
    user_id: str,
    course_ids: list[str],
    version_ids: list[str],
    binding_ids: list[str],
) -> list[CheckpointFact]:
    """One compact row per checkpoint, regardless of unlimited retry count."""
    dimensions = [
        LearningEvent.payload[key].as_string()
        for key in (
            "course_id",
            "content_version_id",
            "course_path_binding_id",
            "knowledge_point_source_id",
            "path_type",
            "block_source_id",
        )
    ]
    result = LearningEvent.payload["result"]
    scope = (
        LearningEvent.user_id == user_id,
        LearningEvent.event_type == "checkpoint_attempted",
        dimensions[0].in_(course_ids),
        dimensions[1].in_(version_ids),
        dimensions[2].in_(binding_ids),
    )
    stats = (
        select(
            *[column.label(f"scope_{i}") for i, column in enumerate(dimensions)],
            func.min(LearningEvent.occurred_at).label("first_at"),
            func.max(
                case(
                    (
                        (
                            result["correct"].as_boolean().is_(True)
                            & (result["practice_role"].as_string() == "transfer")
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("transfer_passed"),
            func.max(
                case(
                    (
                        (
                            result["independent"].as_boolean().is_(True)
                            & (result["practice_role"].as_string() == "transfer")
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("independent_transfer"),
            func.max(
                case((result["delayed_review_passed"].as_boolean().is_(True), 1), else_=0)
            ).label("delayed_passed"),
        )
        .where(*scope)
        .group_by(*dimensions)
        .subquery()
    )
    latest = (
        select(
            *[column.label(f"scope_{i}") for i, column in enumerate(dimensions)],
            LearningEvent.id.label("event_id"),
            result["correct"].as_boolean().label("correct"),
            func.row_number()
            .over(
                partition_by=dimensions,
                order_by=(LearningEvent.occurred_at.desc(), LearningEvent.id.desc()),
            )
            .label("row_rank"),
        )
        .where(*scope)
        .subquery()
    )
    joins = [stats.c[f"scope_{i}"] == latest.c[f"scope_{i}"] for i in range(6)]
    rows = db.execute(
        select(stats, latest.c.event_id, latest.c.correct)
        .join(latest, and_(*joins))
        .where(latest.c.row_rank == 1)
    ).mappings()
    return [
        CheckpointFact(
            course_id=row["scope_0"],
            version_id=row["scope_1"],
            binding_id=row["scope_2"],
            point_id=row["scope_3"],
            path_type=row["scope_4"],
            block_id=row["scope_5"],
            latest_event_id=row["event_id"],
            latest_correct=row["correct"],
            transfer_passed=bool(row["transfer_passed"]),
            independent_transfer=bool(row["independent_transfer"]),
            delayed_passed=bool(row["delayed_passed"]),
            first_at=_utc(row["first_at"]),
        )
        for row in rows
    ]


def read_checkpoint_progress(
    db: Session,
    user_id: str,
    context: CheckpointContext,
) -> CheckpointProgressRead:
    facts = [
        fact
        for fact in load_checkpoint_facts(
            db,
            user_id,
            [context.course_id],
            [context.content_version_id],
            [context.course_path_binding_id],
        )
        if fact.point_id == context.knowledge_point_source_id
        and fact.path_type == context.path_type
    ]
    events = db.scalars(
        select(LearningEvent)
        .where(
            LearningEvent.id.in_([fact.latest_event_id for fact in facts]),
            LearningEvent.user_id == user_id,
        )
        .order_by(LearningEvent.occurred_at, LearningEvent.id)
    )
    attempts = [CheckpointAttemptRead.model_validate(event.payload["result"]) for event in events]
    # The caller has authorized the current lesson. Read only this student's
    # own non-graded responses for the same course, path and point, including
    # retired lesson versions; never return old course content or other users.
    history_scope = select(LearningEvent).where(
        LearningEvent.user_id == user_id,
        LearningEvent.event_type == "checkpoint_attempted",
        LearningEvent.payload["course_id"].as_string() == context.course_id,
        LearningEvent.payload["knowledge_point_source_id"].as_string()
        == context.knowledge_point_source_id,
        LearningEvent.payload["path_type"].as_string() == context.path_type,
    )
    history_total = db.scalar(history_scope.with_only_columns(func.count())) or 0
    fingerprint = LearningEvent.payload["numeric_question_fingerprint"].as_string()
    seen_fingerprints = list(db.scalars(
        history_scope.with_only_columns(fingerprint).where(fingerprint.is_not(None)).distinct()
    ))
    history = []
    history_incomplete = False
    for event in db.scalars(history_scope.order_by(
        LearningEvent.occurred_at.desc(), LearningEvent.id.desc()
    ).limit(20)):
        try:
            history.append(CheckpointHistoryItem(
                content_version_id=event.payload["content_version_id"],
                result=CheckpointAttemptRead.model_validate(event.payload["result"]),
            ))
        except (KeyError, TypeError, ValidationError):
            # Keep the source event; an incompatible old record must not stop
            # current learning or be silently presented as fully recovered.
            history_incomplete = True
    return CheckpointProgressRead(
        attempts=attempts,
        completed_count=len(facts),
        independent_transfer_count=sum(fact.independent_transfer for fact in facts),
        delayed_review_count=sum(fact.delayed_passed for fact in facts),
        review_available_at=min(fact.first_at for fact in facts) + timedelta(hours=24)
        if facts
        else None,
        history=history,
        history_total=history_total,
        history_incomplete=history_incomplete,
        seen_question_fingerprints=seen_fingerprints,
    )


def submit_checkpoint(
    db: Session,
    user_id: str,
    payload: CheckpointAttemptCreate,
    block: TeachingContentBlock,
) -> CheckpointAttemptRead:
    snapshot = payload.model_dump(mode="json")

    def replay(event: LearningEvent) -> CheckpointAttemptRead:
        if event.event_type != "checkpoint_attempted" or event.payload.get("request") != snapshot:
            raise HTTPException(409, detail={"code": "idempotency_conflict"})
        return CheckpointAttemptRead.model_validate(event.payload["result"])

    existing = db.scalar(
        select(LearningEvent).where(
            LearningEvent.user_id == user_id,
            LearningEvent.client_event_id == payload.client_event_id,
        )
    )
    if existing is not None:
        return replay(existing)
    data = block.payload if isinstance(block.payload, dict) else {}
    if data.get("kind") != "checkpoint" or data.get("assessment_mode") != "formative_not_graded":
        raise HTTPException(409, detail={"code": "checkpoint_not_interactive"})
    numeric = data.get("response_format") == "numeric_fields"
    options = data.get("options", [])
    if numeric and options is None:
        options = []
    if not isinstance(options, dict | list) or not all(isinstance(key, str) for key in options):
        raise HTTPException(409, detail={"code": "checkpoint_answer_unverified"})
    keys = (
        set(options)
        if isinstance(options, dict)
        else {chr(65 + index) for index in range(len(options))}
    )
    answer_key = data.get("answer_key")
    correct: bool | None = None
    incorrect_fields: list[str] = []
    question_fingerprint: str | None = None
    if numeric:
        try:
            definition = numeric_checkpoint_definition(data)
        except ValueError as error:
            raise HTTPException(409, detail={"code": "checkpoint_answer_unverified"}) from error
        try:
            if payload.selected:
                raise ValueError("unexpected_option")
            values = definition.parse_response(payload.reflection)
        except ValueError as error:
            raise HTTPException(422, detail={"code": "checkpoint_response_required"}) from error
        incorrect_fields = [field.id for field in definition.fields
                            if values[field.id] != definition.answer_values[field.id]]
        question_fingerprint = definition.fingerprint()
        correct = not incorrect_fields
    elif keys:
        if payload.selected not in keys:
            raise HTTPException(422, detail={"code": "checkpoint_option_invalid"})
        if answer_key not in keys:
            raise HTTPException(409, detail={"code": "checkpoint_answer_unverified"})
        correct = payload.selected == answer_key
    elif not payload.reflection.strip() or payload.selected:
        raise HTTPException(422, detail={"code": "checkpoint_response_required"})
    history_query = checkpoint_query(user_id, payload)
    first_at = db.scalar(
        history_query.with_only_columns(LearningEvent.occurred_at)
        .order_by(LearningEvent.occurred_at)
        .limit(1)
    )
    previous_block = db.scalar(
        history_query.with_only_columns(LearningEvent.id)
        .where(
            LearningEvent.payload["block_source_id"].as_string() == block.source_id,
        )
        .limit(1)
    )
    if numeric:
        previous_block = db.scalar(select(LearningEvent.id).where(
            LearningEvent.user_id == user_id,
            LearningEvent.event_type == "checkpoint_attempted",
            LearningEvent.payload["course_id"].as_string() == payload.course_id,
            LearningEvent.payload["knowledge_point_source_id"].as_string()
            == payload.knowledge_point_source_id,
            LearningEvent.payload["path_type"].as_string() == payload.path_type,
            LearningEvent.payload["numeric_question_fingerprint"].as_string()
            == question_fingerprint,
        ).limit(1))
    now = datetime.now(UTC)
    default_role = "transfer" if numeric else "reflection" if not keys else "concept"
    role = str(data.get("practice_role", default_role))
    if role == "delayed_review" and (
        first_at is None or now - _utc(first_at) < timedelta(hours=24)
    ):
        raise HTTPException(409, detail={"code": "checkpoint_review_not_due"})
    independent = (
        correct is True
        and payload.hints_used == 0
        and not payload.explanation_viewed
        and previous_block is None
    )
    delayed = independent and role == "delayed_review"
    event = LearningEvent(
        user_id=user_id,
        event_type="checkpoint_attempted",
        client_event_id=payload.client_event_id,
        occurred_at=now,
        payload={
            **payload.model_dump(mode="json", exclude={"selected", "reflection"}),
            "request": snapshot,
            **({"numeric_question_fingerprint": question_fingerprint} if numeric else {}),
        },
    )
    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
            result = CheckpointAttemptRead(
                event_id=event.id,
                block_source_id=block.source_id,
                selected=payload.selected,
                reflection=payload.reflection,
                correct=correct,
                independent=independent,
                delayed_review_passed=delayed,
                practice_role=role,
                hints_used=payload.hints_used,
                explanation_viewed=payload.explanation_viewed,
                submitted_at=now,
                incorrect_fields=incorrect_fields,
                question_fingerprint=question_fingerprint,
            )
            event.payload = {**event.payload, "result": result.model_dump(mode="json")}
            db.flush()
    except IntegrityError:
        duplicate = db.scalar(
            select(LearningEvent).where(
                LearningEvent.user_id == user_id,
                LearningEvent.client_event_id == payload.client_event_id,
            )
        )
        if duplicate is None:
            raise
        return replay(duplicate)
    return result
