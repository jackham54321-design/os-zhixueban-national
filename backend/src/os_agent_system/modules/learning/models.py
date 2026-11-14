from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from os_agent_system.core.database import Base
from os_agent_system.core.types import new_id, utc_now


class LearningPath(Base):
    __tablename__ = "learning_paths"
    __table_args__ = (
        Index(
            "uq_learning_paths_bound_generation",
            "user_id",
            "course_id",
            "course_path_binding_id",
            "path_type",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NOT NULL"),
            sqlite_where=text("course_path_binding_id IS NOT NULL"),
        ),
        Index(
            "uq_learning_paths_unbound_legacy",
            "user_id",
            "course_id",
            "content_version_id",
            "path_type",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NULL"),
            sqlite_where=text("course_path_binding_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT"),
        index=True,
    )
    path_type: Mapped[str] = mapped_column(String(64))
    target: Mapped[str | None] = mapped_column(String(120))
    ordered_stage_source_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    current_stage_source_id: Mapped[str | None] = mapped_column(String(64))
    current_knowledge_point_source_id: Mapped[str | None] = mapped_column(String(64))
    last_position: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="active")
    algorithm_version: Mapped[str] = mapped_column(String(40), default="path-v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class LearningSession(Base):
    __tablename__ = "learning_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey(
            "course_path_content_bindings.id",
            name="fk_learning_sessions_path_binding",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    learning_path_id: Mapped[str | None] = mapped_column(ForeignKey("learning_paths.id"))
    stage_source_id: Mapped[str | None] = mapped_column(String(64))
    current_chapter: Mapped[str | None] = mapped_column(String(255))
    last_position: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="active")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LearningEvent(Base):
    __tablename__ = "learning_events"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "client_event_id",
            name="uq_learning_events_user_client_event_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    client_event_id: Mapped[str | None] = mapped_column(String(120))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class QuestionAttempt(Base):
    __tablename__ = "question_attempts"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "client_event_id",
            name="uq_question_attempts_user_client_event_id",
        ),
        UniqueConstraint(
            "stage_attempt_id",
            "question_source_id",
            name="uq_question_attempts_stage_question",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    stage_attempt_id: Mapped[str] = mapped_column(
        ForeignKey("stage_attempts.id"),
        index=True,
    )
    stage_source_id: Mapped[str | None] = mapped_column(String(64))
    question_source_id: Mapped[str] = mapped_column(String(64), index=True)
    knowledge_point_source_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    response: Mapped[dict[str, Any] | list[Any] | str | float | int | None] = mapped_column(JSON)
    correct: Mapped[bool | None] = mapped_column(Boolean)
    score: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float | None] = mapped_column(Float)
    scoring_method: Mapped[str] = mapped_column(String(80))
    scoring_version: Mapped[str] = mapped_column(String(40))
    scoring_evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    review_status: Mapped[str] = mapped_column(String(40), default="not_required")
    client_event_id: Mapped[str] = mapped_column(String(120))
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class QuestionGradingReviewDecision(Base):
    __tablename__ = "question_grading_review_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('approve_score', 'override_score')",
            name="ck_question_grading_review_decisions_decision",
        ),
        CheckConstraint(
            "provisional_score >= 0 AND provisional_score <= 1",
            name="ck_question_grading_review_decisions_provisional_score",
        ),
        CheckConstraint(
            "final_score >= 0 AND final_score <= 1",
            name="ck_question_grading_review_decisions_final_score",
        ),
        CheckConstraint(
            "length(trim(reason)) > 0",
            name="ck_question_grading_review_decisions_reason_nonblank",
        ),
        UniqueConstraint(
            "question_attempt_id",
            name="uq_question_grading_review_decisions_attempt",
        ),
        UniqueConstraint(
            "teacher_user_id",
            "request_id",
            name="uq_question_grading_review_decisions_teacher_request",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    question_attempt_id: Mapped[str] = mapped_column(
        ForeignKey("question_attempts.id", ondelete="CASCADE")
    )
    course_id: Mapped[str] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), index=True
    )
    teacher_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    decision: Mapped[str] = mapped_column(String(32))
    provisional_score: Mapped[float] = mapped_column(Float)
    final_score: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(Text)
    request_id: Mapped[str] = mapped_column(String(120))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class StageAttempt(Base):
    __tablename__ = "stage_attempts"
    __table_args__ = (
        CheckConstraint(
            "path_type IN ('beginner', 'final_review', 'exam_408')",
            name="ck_stage_attempts_path_type",
        ),
        Index(
            "uq_stage_attempts_bound_generation_budget",
            "user_id",
            "course_id",
            "course_path_binding_id",
            "path_type",
            "stage_source_id",
            "attempt_number",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NOT NULL"),
            sqlite_where=text("course_path_binding_id IS NOT NULL"),
        ),
        Index(
            "uq_stage_attempts_unbound_legacy_budget",
            "user_id",
            "course_id",
            "content_version_id",
            "path_type",
            "stage_source_id",
            "attempt_number",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NULL"),
            sqlite_where=text("course_path_binding_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("learning_sessions.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT"), index=True
    )
    path_type: Mapped[str] = mapped_column(String(64), default="beginner")
    stage_source_id: Mapped[str] = mapped_column(String(64))
    blueprint_source_id: Mapped[str] = mapped_column(String(64))
    attempt_number: Mapped[int] = mapped_column(Integer)
    random_seed: Mapped[int] = mapped_column(Integer)
    question_source_ids: Mapped[list[str]] = mapped_column(JSON)
    excluded_question_source_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    composition_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSON)
    score: Mapped[float | None] = mapped_column(Float)
    core_score: Mapped[float | None] = mapped_column(Float)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    weak_knowledge_point_source_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    evaluation_version: Mapped[str] = mapped_column(String(40), default="stage-eval-v2")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MasteryState(Base):
    __tablename__ = "mastery_states"
    __table_args__ = (
        Index(
            "uq_mastery_states_bound_generation",
            "user_id",
            "course_id",
            "course_path_binding_id",
            "knowledge_point_source_id",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NOT NULL"),
            sqlite_where=text("course_path_binding_id IS NOT NULL"),
        ),
        Index(
            "uq_mastery_states_unbound_legacy",
            "user_id",
            "course_id",
            "content_version_id",
            "knowledge_point_source_id",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NULL"),
            sqlite_where=text("course_path_binding_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT"), index=True
    )
    knowledge_point_source_id: Mapped[str] = mapped_column(String(64), index=True)
    mastery: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    algorithm_version: Mapped[str] = mapped_column(String(40), default="mastery-ewma-v1")
    last_attempt_id: Mapped[str | None] = mapped_column(ForeignKey("question_attempts.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class MasteryInheritanceRecord(Base):
    __tablename__ = "mastery_inheritance_records"
    __table_args__ = (
        CheckConstraint(
            "status IN ('inherited', 'review_required', 'preserved')",
            name="ck_mastery_inheritance_records_status",
        ),
        UniqueConstraint(
            "user_id",
            "course_id",
            "target_content_version_id",
            "target_knowledge_point_source_id",
            "rule_version",
            name="uq_mastery_inheritance_records_target_rule",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    source_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    target_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    source_knowledge_point_source_id: Mapped[str | None] = mapped_column(String(64))
    target_knowledge_point_source_id: Mapped[str] = mapped_column(String(64))
    source_mastery_state_id: Mapped[str | None] = mapped_column(
        ForeignKey("mastery_states.id", ondelete="RESTRICT")
    )
    target_mastery_state_id: Mapped[str | None] = mapped_column(
        ForeignKey("mastery_states.id", ondelete="RESTRICT")
    )
    status: Mapped[str] = mapped_column(String(40))
    reason_code: Mapped[str] = mapped_column(String(80))
    rule_version: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MasteryInheritanceRun(Base):
    __tablename__ = "mastery_inheritance_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed')",
            name="ck_mastery_inheritance_runs_status",
        ),
        CheckConstraint(
            "eligible_learner_count >= 0 AND inherited_count >= 0 "
            "AND review_required_count >= 0 AND preserved_count >= 0",
            name="ck_mastery_inheritance_runs_nonnegative_counts",
        ),
        UniqueConstraint(
            "course_id",
            "source_content_version_id",
            "target_content_version_id",
            "rule_version",
            name="uq_mastery_inheritance_runs_course_versions_rule",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    source_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    target_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    rule_version: Mapped[str] = mapped_column(String(40))
    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[str] = mapped_column(String(40), default="running")
    eligible_learner_count: Mapped[int] = mapped_column(Integer, default=0)
    inherited_count: Mapped[int] = mapped_column(Integer, default=0)
    review_required_count: Mapped[int] = mapped_column(Integer, default=0)
    preserved_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MasteryInheritanceReview(Base):
    __tablename__ = "mastery_inheritance_reviews"
    __table_args__ = (
        CheckConstraint(
            "status = 'acknowledged'",
            name="ck_mastery_inheritance_reviews_status",
        ),
        Index(
            "uq_mir_reviews_bound_generation_key",
            "review_key",
            "course_path_binding_id",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NOT NULL"),
            sqlite_where=text("course_path_binding_id IS NOT NULL"),
        ),
        Index(
            "uq_mir_reviews_unbound_legacy_key",
            "review_key",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NULL"),
            sqlite_where=text("course_path_binding_id IS NULL"),
        ),
        UniqueConstraint(
            "id",
            "binding_chain_key",
            name="uq_mir_review_chain_key",
        ),
        Index(
            "ix_mir_reviews_course_path_binding_id",
            "course_path_binding_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    review_key: Mapped[str] = mapped_column(String(64), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT")
    )
    binding_chain_key: Mapped[str] = mapped_column(
        String(38),
        Computed(
            "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || id "
            "ELSE 'b:' || course_path_binding_id END",
            persisted=True,
        ),
    )
    source_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    target_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    source_knowledge_point_source_id: Mapped[str | None] = mapped_column(String(64))
    target_knowledge_point_source_id: Mapped[str] = mapped_column(String(64))
    reason_code: Mapped[str] = mapped_column(String(80))
    rule_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(40), default="acknowledged")
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MasteryInheritanceReviewDisposition(Base):
    __tablename__ = "mastery_inheritance_review_dispositions"
    __table_args__ = (
        CheckConstraint(
            "action IN ('none', 'student_recheck', 'content_revision')",
            name="ck_mastery_inheritance_review_dispositions_action",
        ),
        UniqueConstraint(
            "review_id",
            "client_event_id",
            name="uq_mastery_inheritance_review_dispositions_event",
        ),
        UniqueConstraint("id", "binding_chain_key", name="uq_mird_chain_key"),
        ForeignKeyConstraint(
            ["review_id", "review_binding_key"],
            [
                "mastery_inheritance_reviews.id",
                "mastery_inheritance_reviews.binding_chain_key",
            ],
            name="fk_mird_review_chain",
            ondelete="CASCADE",
        ),
        Index(
            "ix_mird_course_path_binding_id",
            "course_path_binding_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    review_id: Mapped[str] = mapped_column(
        ForeignKey("mastery_inheritance_reviews.id", ondelete="CASCADE"), index=True
    )
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT")
    )
    review_binding_key: Mapped[str] = mapped_column(
        String(38),
        Computed(
            "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || review_id "
            "ELSE 'b:' || course_path_binding_id END",
            persisted=True,
        ),
    )
    binding_chain_key: Mapped[str] = mapped_column(
        String(38),
        Computed(
            "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || id "
            "ELSE 'b:' || course_path_binding_id END",
            persisted=True,
        ),
    )
    client_event_id: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)
    supersedes_disposition_id: Mapped[str | None] = mapped_column(
        ForeignKey("mastery_inheritance_review_dispositions.id", ondelete="RESTRICT")
    )
    decided_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MasteryInheritanceRecheckAssignmentRun(Base):
    __tablename__ = "mastery_inheritance_recheck_assignment_runs"
    __table_args__ = (
        CheckConstraint(
            "status = 'assigned'",
            name="ck_mastery_inheritance_recheck_assignment_runs_status",
        ),
        CheckConstraint(
            "eligible_learner_count >= 0 AND assigned_learner_count >= 0",
            name="ck_mira_runs_nonnegative_counts",
        ),
        UniqueConstraint(
            "review_disposition_id",
            name="uq_mastery_inheritance_recheck_assignment_runs_disposition",
        ),
        UniqueConstraint("id", "binding_chain_key", name="uq_mira_run_chain_key"),
        ForeignKeyConstraint(
            ["review_disposition_id", "disposition_binding_key"],
            [
                "mastery_inheritance_review_dispositions.id",
                "mastery_inheritance_review_dispositions.binding_chain_key",
            ],
            name="fk_mira_run_disp_chain",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "review_disposition_id",
            "client_event_id",
            name="uq_mastery_inheritance_recheck_assignment_runs_event",
        ),
        Index(
            "ix_mira_runs_course_path_binding_id",
            "course_path_binding_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    review_disposition_id: Mapped[str] = mapped_column(
        ForeignKey(
            "mastery_inheritance_review_dispositions.id",
            ondelete="RESTRICT",
        ),
        index=True,
    )
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT")
    )
    disposition_binding_key: Mapped[str] = mapped_column(
        String(38),
        Computed(
            "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || review_disposition_id "
            "ELSE 'b:' || course_path_binding_id END",
            persisted=True,
        ),
    )
    binding_chain_key: Mapped[str] = mapped_column(
        String(38),
        Computed(
            "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || id "
            "ELSE 'b:' || course_path_binding_id END",
            persisted=True,
        ),
    )
    target_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    target_knowledge_point_source_id: Mapped[str] = mapped_column(String(64))
    stage_source_id: Mapped[str] = mapped_column(String(64))
    client_event_id: Mapped[str] = mapped_column(String(120))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="assigned")
    eligible_learner_count: Mapped[int] = mapped_column(Integer, default=0)
    assigned_learner_count: Mapped[int] = mapped_column(Integer, default=0)
    assigned_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class MasteryInheritanceRecheckAssignment(Base):
    __tablename__ = "mastery_inheritance_recheck_assignments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('assigned', 'completed', 'cancelled')",
            name="ck_mastery_inheritance_recheck_assignments_status",
        ),
        UniqueConstraint(
            "assignment_run_id",
            "user_id",
            name="uq_mastery_inheritance_recheck_assignments_run_user",
        ),
        ForeignKeyConstraint(
            ["assignment_run_id", "run_binding_key"],
            [
                "mastery_inheritance_recheck_assignment_runs.id",
                "mastery_inheritance_recheck_assignment_runs.binding_chain_key",
            ],
            name="fk_mira_assignment_run_chain",
            ondelete="CASCADE",
        ),
        Index(
            "ix_mira_assignments_course_path_binding_id",
            "course_path_binding_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    assignment_run_id: Mapped[str] = mapped_column(
        ForeignKey("mastery_inheritance_recheck_assignment_runs.id", ondelete="CASCADE"),
        index=True,
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT")
    )
    run_binding_key: Mapped[str] = mapped_column(
        String(38),
        Computed(
            "CASE WHEN course_path_binding_id IS NULL THEN 'l:' || assignment_run_id "
            "ELSE 'b:' || course_path_binding_id END",
            persisted=True,
        ),
    )
    target_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    target_knowledge_point_source_id: Mapped[str] = mapped_column(String(64))
    stage_source_id: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="assigned")
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completion_attempt_id: Mapped[str | None] = mapped_column(
        ForeignKey("question_attempts.id", ondelete="RESTRICT"), index=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason_code: Mapped[str | None] = mapped_column(String(80))


class WrongBookEntry(Base):
    __tablename__ = "wrong_book_entries"
    __table_args__ = (
        Index(
            "uq_wrong_book_entries_bound_generation",
            "user_id",
            "course_id",
            "course_path_binding_id",
            "question_source_id",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NOT NULL"),
            sqlite_where=text("course_path_binding_id IS NOT NULL"),
        ),
        Index(
            "uq_wrong_book_entries_unbound_legacy",
            "user_id",
            "course_id",
            "content_version_id",
            "question_source_id",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NULL"),
            sqlite_where=text("course_path_binding_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT"), index=True
    )
    question_source_id: Mapped[str] = mapped_column(String(64))
    knowledge_point_source_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    error_count: Mapped[int] = mapped_column(Integer, default=1)
    last_attempt_id: Mapped[str] = mapped_column(ForeignKey("question_attempts.id"))
    last_error_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="open")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class Recommendation(Base):
    __tablename__ = "recommendations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[str | None] = mapped_column(ForeignKey("learning_sessions.id"))
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    recommendation_type: Mapped[str] = mapped_column(String(64))
    target_source_id: Mapped[str] = mapped_column(String(64))
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    explanation: Mapped[str] = mapped_column(Text)
    algorithm_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ReviewSchedule(Base):
    __tablename__ = "review_schedules"
    __table_args__ = (
        Index(
            "uq_review_schedules_bound_generation",
            "user_id",
            "course_id",
            "course_path_binding_id",
            "knowledge_point_source_id",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NOT NULL"),
            sqlite_where=text("course_path_binding_id IS NOT NULL"),
        ),
        Index(
            "uq_review_schedules_unbound_legacy",
            "user_id",
            "course_id",
            "content_version_id",
            "knowledge_point_source_id",
            unique=True,
            postgresql_where=text("course_path_binding_id IS NULL"),
            sqlite_where=text("course_path_binding_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    content_version_id: Mapped[str] = mapped_column(ForeignKey("content_versions.id"))
    course_path_binding_id: Mapped[str | None] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT"), index=True
    )
    knowledge_point_source_id: Mapped[str] = mapped_column(String(64))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    interval_days: Mapped[int] = mapped_column(Integer, default=1)
    ease_factor: Mapped[float] = mapped_column(Float, default=2.5)
    status: Mapped[str] = mapped_column(String(32), default="scheduled")
    algorithm_version: Mapped[str] = mapped_column(String(40), default="review-sm2-v1")
