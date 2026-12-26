from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    KnowledgePoint,
    TeachingContentBlock,
)
from os_agent_system.modules.learning.checkpoints import CheckpointContext
from os_agent_system.modules.learning.models import LearningEvent


class ContentFeedbackCreate(CheckpointContext):
    client_event_id: str = Field(pattern=r"^feedback:[0-9a-f-]{36}$")
    block_source_id: str | None = Field(default=None, max_length=64)
    category: Literal["knowledge", "answer", "unclear", "other"]
    message: str = Field(min_length=1, max_length=1200)


class ContentFeedbackResolve(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_event_id: str = Field(pattern=r"^feedback-resolve:[0-9a-f-]{36}$")
    action: Literal["clarified", "correction_planned", "corrected"]
    note: str = Field(min_length=1, max_length=1200)
    corrected_content_version_id: str | None = Field(default=None, max_length=36)


class ContentFeedbackRead(BaseModel):
    id: str
    course_id: str
    content_version_id: str
    course_path_binding_id: str
    path_type: str
    knowledge_point_source_id: str
    block_source_id: str | None
    category: str
    message: str
    submitted_at: datetime
    status: str
    resolution_note: str | None = None
    corrected_content_version_id: str | None = None


class FeedbackCorrectionVersionRead(BaseModel):
    id: str
    label: str
    path_type: str


class ContentFeedbackList(BaseModel):
    items: list[ContentFeedbackRead]
    next_cursor: str | None
    correction_versions: list[FeedbackCorrectionVersionRead] = Field(default_factory=list)


def feedback_view(
    event: LearningEvent,
    decision: LearningEvent | None = None,
) -> ContentFeedbackRead:
    return ContentFeedbackRead(
        id=event.id,
        course_id=event.payload["course_id"],
        content_version_id=event.payload["content_version_id"],
        course_path_binding_id=event.payload["course_path_binding_id"],
        path_type=event.payload["path_type"],
        knowledge_point_source_id=event.payload["knowledge_point_source_id"],
        block_source_id=event.payload.get("block_source_id"),
        category=event.payload["category"],
        message=event.payload["message"],
        submitted_at=(
            event.occurred_at.replace(tzinfo=UTC)
            if event.occurred_at.tzinfo is None
            else event.occurred_at.astimezone(UTC)
        ),
        status=decision.payload["action"] if decision else "pending",
        resolution_note=decision.payload["note"] if decision else None,
        corrected_content_version_id=decision.payload.get("corrected_content_version_id")
        if decision
        else None,
    )


def append_feedback_event(
    db: Session,
    *,
    user_id: str,
    event_type: str,
    client_event_id: str,
    snapshot: dict[str, object],
) -> LearningEvent:
    def existing() -> LearningEvent | None:
        return db.scalar(
            select(LearningEvent).where(
                LearningEvent.user_id == user_id,
                LearningEvent.client_event_id == client_event_id,
            )
        )

    def replay(event: LearningEvent) -> LearningEvent:
        if event.event_type != event_type or event.payload != snapshot:
            raise HTTPException(409, detail={"code": "idempotency_conflict"})
        return event

    duplicate = existing()
    if duplicate:
        return replay(duplicate)
    event = LearningEvent(
        user_id=user_id, event_type=event_type, client_event_id=client_event_id, payload=snapshot
    )
    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
    except IntegrityError:
        duplicate = existing()
        if duplicate is None:
            raise
        return replay(duplicate)
    return event


def feedback_list(
    db: Session,
    course_id: str,
    cursor: str | None,
    *,
    user_id: str | None = None,
    context: CheckpointContext | None = None,
    include_history: bool = False,
    include_correction_versions: bool = False,
) -> ContentFeedbackList:
    query = select(LearningEvent).where(
        LearningEvent.event_type == "content_feedback_submitted",
        LearningEvent.payload["course_id"].as_string() == course_id,
    )
    if user_id:
        query = query.where(LearningEvent.user_id == user_id)
    if context:
        query = query.where(
            LearningEvent.payload["knowledge_point_source_id"].as_string()
            == context.knowledge_point_source_id,
            LearningEvent.payload["path_type"].as_string() == context.path_type,
        )
        if not include_history:
            query = query.where(
                LearningEvent.payload["content_version_id"].as_string()
                == context.content_version_id,
                LearningEvent.payload["course_path_binding_id"].as_string()
                == context.course_path_binding_id,
            )
    if cursor:
        anchor = db.get(LearningEvent, cursor)
        if (
            not anchor
            or anchor.event_type != "content_feedback_submitted"
            or anchor.payload.get("course_id") != course_id
            or (user_id and anchor.user_id != user_id)
            or (
                context
                and (
                    anchor.payload.get("knowledge_point_source_id")
                    != context.knowledge_point_source_id
                    or anchor.payload.get("path_type") != context.path_type
                    or (
                        not include_history
                        and (
                            anchor.payload.get("content_version_id") != context.content_version_id
                            or anchor.payload.get("course_path_binding_id")
                            != context.course_path_binding_id
                        )
                    )
                )
            )
        ):
            raise HTTPException(404, detail={"code": "feedback_cursor_not_found"})
        query = query.where(
            (LearningEvent.occurred_at < anchor.occurred_at)
            | ((LearningEvent.occurred_at == anchor.occurred_at) & (LearningEvent.id < anchor.id))
        )
    events = list(
        db.scalars(
            query.order_by(LearningEvent.occurred_at.desc(), LearningEvent.id.desc()).limit(101)
        )
    )
    ids = [event.id for event in events[:100]]
    ranked_decisions = (
        select(
            LearningEvent.id.label("id"),
            func.row_number()
            .over(
                partition_by=LearningEvent.payload["feedback_id"].as_string(),
                order_by=(LearningEvent.occurred_at.desc(), LearningEvent.id.desc()),
            )
            .label("row_rank"),
        )
        .where(
            LearningEvent.event_type == "content_feedback_resolved",
            LearningEvent.payload["course_id"].as_string() == course_id,
            LearningEvent.payload["feedback_id"].as_string().in_(ids),
        )
        .subquery()
    )
    decisions = list(
        db.scalars(
            select(LearningEvent)
            .join(ranked_decisions, ranked_decisions.c.id == LearningEvent.id)
            .where(ranked_decisions.c.row_rank == 1)
        )
    )
    latest = {decision.payload["feedback_id"]: decision for decision in decisions}
    corrections = []
    if include_correction_versions:
        course = db.get(Course, course_id)
        versions = db.execute(select(ContentVersion, CoursePathContentBinding.path_type).join(
            CoursePathContentBinding,
            CoursePathContentBinding.content_version_id == ContentVersion.id,
        ).where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.status == "active",
            CoursePathContentBinding.path_type.in_(("course_current", "exam_408")),
            ContentVersion.status == "published",
        )).tuples()
        corrections = [FeedbackCorrectionVersionRead(id=version.id, label=version.label,
                       path_type="exam_408" if path == "exam_408" else "beginner")
                       for version, path in versions
                       if path == "exam_408"
                       or (course and course.current_content_version_id == version.id)]
    return ContentFeedbackList(
        items=[feedback_view(event, latest.get(event.id)) for event in events[:100]],
        next_cursor=events[99].id if len(events) > 100 else None,
        correction_versions=corrections,
    )


def feedback_location_signature(
    db: Session,
    version_id: str,
    point_source_id: str,
    block_source_id: str | None,
) -> str | None:
    point = db.scalar(
        select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == version_id,
            KnowledgePoint.source_id == point_source_id,
            KnowledgePoint.review_status == "approved",
        )
    )
    if point is None:
        return None
    query = select(TeachingContentBlock).where(
        TeachingContentBlock.content_version_id == version_id,
        TeachingContentBlock.knowledge_point_id == point.id,
        TeachingContentBlock.review_status == "approved",
    )
    if block_source_id:
        query = query.where(TeachingContentBlock.source_id == block_source_id)
    blocks = list(db.scalars(query.order_by(TeachingContentBlock.block_order)))
    if not blocks:
        return None
    assets = {
        asset.source_id: asset.hash_manifest
        for asset in db.scalars(
            select(ContentAsset).where(
                ContentAsset.content_version_id == version_id,
                ContentAsset.source_id.in_(
                    [block.asset_source_id for block in blocks if block.asset_source_id]
                ),
            )
        )
    }
    content = [
        (
            block.block_type,
            block.title,
            block.text,
            block.payload,
            assets.get(block.asset_source_id or ""),
        )
        for block in blocks
    ]
    return hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
