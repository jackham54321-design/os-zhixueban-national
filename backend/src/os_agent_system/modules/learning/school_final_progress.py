"""Account-scoped, append-only local self-check drafts. Never writes formal attempts."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from os_agent_system.modules.learning.models import LearningEvent
from os_agent_system.modules.learning.school_final_bank import (
    BANK_SHA256,
    SchoolFinalBank,
    SchoolFinalBankError,
    select_school_final_questions,
)
from os_agent_system.modules.learning.school_final_local import SchoolFinalLocalRequest

EVENT_TYPE = "school_final_practice_saved"
TOPIC_EVENT_TYPE = "school_final_topic_completion_saved"
VARIANT_TOPICS = frozenset({"pipeline", "file-directory", "file-linked", "file-bitmap"})


class PracticeScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: str = Field(max_length=36)
    topic_id: str = Field(default="", max_length=64)
    practice_mode: Literal["default", "scope", "independent", "variant"] = "default"


class PracticeAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(default="", max_length=10000, strict=True)
    checked: bool = Field(default=False, strict=True)


class PracticeSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selection: SchoolFinalLocalRequest | None = None
    question_ids: tuple[str, ...] = Field(min_length=1, max_length=59)
    responses: dict[str, PracticeAnswer] = Field(default_factory=dict, max_length=59)


class PracticeSave(PracticeScope):
    bank_sha256: str = Field(min_length=64, max_length=64)
    expected_revision: int = Field(strict=True, ge=0, le=2**31 - 2)
    snapshot: PracticeSnapshot


class PracticeProgress(PracticeScope):
    user_id: str
    bank_sha256: str
    revision: int = 0
    saved_at: datetime | None = None
    snapshot: PracticeSnapshot | None = None
    formal_grading: Literal[False] = False


class TopicProgressScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: str = Field(min_length=1, max_length=36)
    topic_id: str = Field(min_length=1, max_length=64)


class TopicProgressSave(TopicProgressScope):
    bank_sha256: str = Field(min_length=64, max_length=64)
    expected_revision: int = Field(strict=True, ge=0, le=2**31 - 2)
    completed: bool = Field(strict=True)


class TopicProgress(TopicProgressScope):
    user_id: str
    bank_sha256: str
    revision: int = 0
    completed: bool = False
    saved_at: datetime | None = None


def _topic_prefix(scope: TopicProgressScope) -> str:
    raw = json.dumps(scope.model_dump(), sort_keys=True)
    return f"sf-topic:{hashlib.sha256(raw.encode()).hexdigest()[:32]}:{BANK_SHA256[:16]}:"


def _validate_topic_scope(scope: TopicProgressScope, bank: SchoolFinalBank) -> None:
    if scope.course_id != bank.course_id or scope.topic_id not in {t.id for t in bank.topics}:
        raise HTTPException(404, detail={"code": "school_final_topic_not_found"})


def _latest_topic(db: Session, user_id: str, scope: TopicProgressScope) -> LearningEvent | None:
    return db.scalar(
        select(LearningEvent)
        .where(
            LearningEvent.user_id == user_id,
            LearningEvent.event_type == TOPIC_EVENT_TYPE,
            LearningEvent.client_event_id.startswith(_topic_prefix(scope)),
            LearningEvent.payload["bank_sha256"].as_string() == BANK_SHA256,
        )
        .order_by(LearningEvent.payload["revision"].as_integer().desc())
        .limit(1)
    )


def _topic_view(
    user_id: str, scope: TopicProgressScope, event: LearningEvent | None
) -> TopicProgress:
    saved_at = None
    if event:
        saved_at = event.occurred_at
        saved_at = (
            saved_at.replace(tzinfo=UTC) if saved_at.tzinfo is None else saved_at.astimezone(UTC)
        )
    return TopicProgress(
        **scope.model_dump(),
        user_id=user_id,
        bank_sha256=BANK_SHA256,
        revision=event.payload["revision"] if event else 0,
        completed=event.payload["completed"] if event else False,
        saved_at=saved_at,
    )


def read_topic_progress(
    db: Session, user_id: str, scope: TopicProgressScope, bank: SchoolFinalBank
) -> TopicProgress:
    _validate_topic_scope(scope, bank)
    return _topic_view(user_id, scope, _latest_topic(db, user_id, scope))


def save_topic_progress(
    db: Session, user_id: str, command: TopicProgressSave, bank: SchoolFinalBank
) -> TopicProgress:
    scope = TopicProgressScope(course_id=command.course_id, topic_id=command.topic_id)
    _validate_topic_scope(scope, bank)
    if command.bank_sha256 != BANK_SHA256:
        raise HTTPException(409, detail={"code": "school_final_progress_bank_changed"})
    revision = command.expected_revision + 1
    payload = {**scope.model_dump(), "bank_sha256": BANK_SHA256,
               "revision": revision, "completed": command.completed}
    latest = _latest_topic(db, user_id, scope)
    if latest and latest.payload == payload:
        return _topic_view(user_id, scope, latest)
    if (latest.payload["revision"] if latest else 0) != command.expected_revision:
        raise HTTPException(409, detail={"code": "school_final_progress_conflict"})
    event = LearningEvent(
        user_id=user_id, event_type=TOPIC_EVENT_TYPE,
        client_event_id=_topic_prefix(scope) + str(revision), payload=payload,
    )
    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
    except IntegrityError as error:
        latest = _latest_topic(db, user_id, scope)
        if latest and latest.payload == payload:
            return _topic_view(user_id, scope, latest)
        raise HTTPException(409, detail={"code": "school_final_progress_conflict"}) from error
    return _topic_view(user_id, scope, event)


def _prefix(scope: PracticeScope) -> str:
    raw = json.dumps(
        scope.model_dump(include={"course_id", "topic_id", "practice_mode"}), sort_keys=True
    )
    return f"sf-progress:{hashlib.sha256(raw.encode()).hexdigest()[:32]}:{BANK_SHA256[:16]}:"


def validate_scope(scope: PracticeScope, bank: SchoolFinalBank) -> None:
    if scope.course_id != bank.course_id or (
        scope.topic_id and scope.topic_id not in {t.id for t in bank.topics}
    ):
        raise HTTPException(404, detail={"code": "school_final_progress_scope_not_found"})
    if (not scope.topic_id and scope.practice_mode != "default") or (
        scope.practice_mode == "variant" and scope.topic_id not in VARIANT_TOPICS
    ):
        raise HTTPException(422, detail={"code": "school_final_progress_invalid_scope"})


def _latest(db: Session, user_id: str, scope: PracticeScope) -> LearningEvent | None:
    return db.scalar(
        select(LearningEvent)
        .where(
            LearningEvent.user_id == user_id,
            LearningEvent.event_type == EVENT_TYPE,
            LearningEvent.client_event_id.startswith(_prefix(scope)),
            LearningEvent.payload["bank_sha256"].as_string() == BANK_SHA256,
        )
        .order_by(LearningEvent.payload["revision"].as_integer().desc())
        .limit(1)
    )


def _view(user_id: str, scope: PracticeScope, event: LearningEvent | None) -> PracticeProgress:
    return PracticeProgress(
        **scope.model_dump(include={"course_id", "topic_id", "practice_mode"}),
        user_id=user_id,
        bank_sha256=BANK_SHA256,
        revision=event.payload["revision"] if event else 0,
        saved_at=(
            event.occurred_at.replace(tzinfo=UTC)
            if event.occurred_at.tzinfo is None
            else event.occurred_at.astimezone(UTC)
        )
        if event
        else None,
        snapshot=PracticeSnapshot.model_validate(event.payload["snapshot"]) if event else None,
    )


def read_progress(
    db: Session, user_id: str, scope: PracticeScope, bank: SchoolFinalBank
) -> PracticeProgress:
    validate_scope(scope, bank)
    return _view(user_id, scope, _latest(db, user_id, scope))


def _validate_snapshot(command: PracticeSave, bank: SchoolFinalBank) -> None:
    snapshot = command.snapshot
    selection = snapshot.selection
    expected: tuple[str, ...]
    if command.practice_mode == "variant":
        expected = (f"SF-VARIANT-{command.topic_id}",)
        if selection is not None:
            raise HTTPException(422, detail={"code": "school_final_progress_invalid_selection"})
        questions = {}
    elif selection is None:
        # Existing original big-question URLs use their already-rendered teacher question.
        expected = tuple(
            q.id
            for q in bank.questions
            if q.kind == "problem" and q.original_id == command.topic_id
        )
        if command.practice_mode != "independent" or len(expected) != 1:
            raise HTTPException(422, detail={"code": "school_final_progress_invalid_selection"})
        questions = {q.id: q for q in bank.questions if q.id in expected}
    else:
        if (
            selection.course_id != command.course_id
            or selection.exclude_ids
            or selection.topic_ids != ((command.topic_id,) if command.topic_id else ())
            or (
                command.practice_mode == "scope"
                and (selection.mode != "writing" or selection.question_count != 1)
            )
        ):
            raise HTTPException(422, detail={"code": "school_final_progress_invalid_selection"})
        try:
            result = select_school_final_questions(
                mode=selection.mode,
                question_count=selection.question_count,
                random_seed=selection.random_seed,
                chapter_order=selection.chapter_order,
                topic_ids=selection.topic_ids,
            )
        except SchoolFinalBankError as error:
            raise HTTPException(422, detail={"code": error.code}) from error
        expected = tuple(q.id for q in result.questions)
        questions = {q.id: q for q in result.questions}
    if snapshot.question_ids != expected or not set(snapshot.responses).issubset(expected):
        raise HTTPException(422, detail={"code": "school_final_progress_invalid_questions"})
    for question_id, response in snapshot.responses.items():
        question = questions.get(question_id)
        if (
            (response.checked and not response.answer.strip())
            or (
                question
                and question.kind == "choice"
                and response.answer not in {"", *(o.id for o in question.options)}
            )
            or (question and question.kind == "written" and len(response.answer) > 2000)
        ):
            raise HTTPException(422, detail={"code": "school_final_progress_invalid_answer"})


def save_progress(
    db: Session, user_id: str, command: PracticeSave, bank: SchoolFinalBank
) -> PracticeProgress:
    validate_scope(command, bank)
    if command.bank_sha256 != BANK_SHA256:
        raise HTTPException(409, detail={"code": "school_final_progress_bank_changed"})
    _validate_snapshot(command, bank)
    revision = command.expected_revision + 1
    payload = {
        **command.model_dump(include={"course_id", "topic_id", "practice_mode"}),
        "bank_sha256": BANK_SHA256,
        "revision": revision,
        "snapshot": command.snapshot.model_dump(mode="json"),
    }
    latest = _latest(db, user_id, command)
    if latest and latest.payload == payload:
        return _view(user_id, command, latest)  # An acknowledged response may have been lost.
    if (latest.payload["revision"] if latest else 0) != command.expected_revision:
        raise HTTPException(409, detail={"code": "school_final_progress_conflict"})
    event = LearningEvent(
        user_id=user_id,
        event_type=EVENT_TYPE,
        client_event_id=_prefix(command) + str(revision),
        payload=payload,
    )
    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
    except IntegrityError as error:
        latest = _latest(db, user_id, command)
        if latest and latest.payload == payload:
            return _view(user_id, command, latest)
        raise HTTPException(409, detail={"code": "school_final_progress_conflict"}) from error
    return _view(user_id, command, event)
