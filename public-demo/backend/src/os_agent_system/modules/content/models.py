from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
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
from sqlalchemy.schema import conv

from os_agent_system.core.database import Base
from os_agent_system.core.types import new_id, utc_now


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    external_subject: Mapped[str | None] = mapped_column(String(255), unique=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(80))


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        CheckConstraint(
            "(scope_type = 'system' AND scope_id IS NULL) OR "
            "(scope_type IN ('course', 'content_version') "
            "AND scope_id IS NOT NULL)",
            name="ck_user_roles_scope_shape",
        ),
        UniqueConstraint(
            "user_id",
            "role_id",
            "scope_type",
            "scope_id",
            name="uq_user_roles_scoped",
        ),
        Index(
            "uq_user_roles_system_scope",
            "user_id",
            "role_id",
            unique=True,
            postgresql_where=text("scope_type = 'system' AND scope_id IS NULL"),
            sqlite_where=text("scope_type = 'system' AND scope_id IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))
    scope_type: Mapped[str] = mapped_column(String(32), default="system")
    scope_id: Mapped[str | None] = mapped_column(String(36))


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="active")
    current_content_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Enrollment(Base):
    __tablename__ = "enrollments"
    __table_args__ = (UniqueConstraint("user_id", "course_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    cohort_code: Mapped[str | None] = mapped_column(String(80))
    learning_goal: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(32), default="active")
    enrolled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class TeacherProgressCohortGrant(Base):
    __tablename__ = "teacher_progress_cohort_grants"
    __table_args__ = (
        CheckConstraint("length(trim(cohort_code)) > 0 AND cohort_code = trim(cohort_code)",
                        name="ck_teacher_progress_cohort_code"),
    )

    teacher_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True)
    cohort_code: Mapped[str] = mapped_column(String(80), primary_key=True)


class ContentVersion(Base):
    __tablename__ = "content_versions"
    __table_args__ = (
        UniqueConstraint("workbook_sha256", "assets_sha256"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    label: Mapped[str] = mapped_column(String(80))
    workbook_sha256: Mapped[str] = mapped_column(String(64))
    assets_sha256: Mapped[str] = mapped_column(String(64))
    source_workbook: Mapped[str] = mapped_column(Text)
    source_assets: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="staging")
    validation_status: Mapped[str] = mapped_column(String(40), default="pending")
    validation_report: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    materialization_sha256: Mapped[str | None] = mapped_column(String(64))
    teacher_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    published_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CoursePathContentBinding(Base):
    __tablename__ = "course_path_content_bindings"
    __table_args__ = (
        CheckConstraint(
            "path_type IN ('exam_408', 'course_current')",
            name="supported_path",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'retired')",
            name="status",
        ),
        UniqueConstraint(
            "id",
            "course_id",
            "content_version_id",
            name="uq_course_path_content_bindings_scope",
        ),
        Index(
            "uq_course_path_content_bindings_active",
            "course_id",
            "path_type",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
        Index(
            "uq_course_path_content_bindings_draft",
            "course_id",
            "path_type",
            unique=True,
            postgresql_where=text("status = 'draft'"),
            sqlite_where=text("status = 'draft'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    course_id: Mapped[str] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), index=True
    )
    path_type: Mapped[str] = mapped_column(String(40))
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="draft")
    bound_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    bound_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )


class ContentReviewQaAuthorization(Base):
    __tablename__ = "content_review_qa_authorizations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'revoked', 'expired')",
            name="status",
        ),
        ForeignKeyConstraint(
            ["course_path_binding_id", "course_id", "content_version_id"],
            [
                "course_path_content_bindings.id",
                "course_path_content_bindings.course_id",
                "course_path_content_bindings.content_version_id",
            ],
            name="fk_content_review_qa_authorizations_scope",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_content_review_qa_authorizations_active",
            "user_id",
            "course_path_binding_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    course_id: Mapped[str] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), index=True
    )
    course_path_binding_id: Mapped[str] = mapped_column(
        ForeignKey("course_path_content_bindings.id", ondelete="RESTRICT"),
        index=True,
    )
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    intended_delta_sha256: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="active")
    usage_counters: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)


class ContentRevisionHandoffBinding(Base):
    __tablename__ = "content_revision_handoff_bindings"
    __table_args__ = (
        CheckConstraint(
            "content_version_id <> revision_base_content_version_id",
            name="ck_content_revision_handoff_bindings_distinct_versions",
        ),
        UniqueConstraint(
            "review_disposition_id",
            "content_version_id",
            name="uq_content_revision_handoff_bindings_disposition_version",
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
    course_id: Mapped[str] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"),
        index=True,
    )
    revision_base_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"),
        index=True,
    )
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"),
        index=True,
    )
    bound_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
    )
    bound_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ContentRevisionHandoffConsumption(Base):
    """Append-only consumption receipt binding a revision handoff to one release."""

    __tablename__ = "content_revision_handoff_consumptions"
    __table_args__ = (
        UniqueConstraint(
            "binding_id",
            name="uq_revision_handoff_consumption_binding",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    binding_id: Mapped[str] = mapped_column(
        ForeignKey("content_revision_handoff_bindings.id", ondelete="RESTRICT"),
        index=True,
    )
    course_id: Mapped[str] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"),
        index=True,
    )
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"),
        index=True,
    )
    release_consumption_id: Mapped[str] = mapped_column(String(36))
    consumed_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
    )
    consumed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ContentStagingRow(Base):
    __tablename__ = "content_staging_rows"
    __table_args__ = (
        UniqueConstraint("content_version_id", "sheet_name", "row_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE"), index=True
    )
    sheet_name: Mapped[str] = mapped_column(String(120))
    row_number: Mapped[int] = mapped_column(Integer)
    source_key: Mapped[str | None] = mapped_column(String(120))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class KnowledgePoint(Base):
    __tablename__ = "knowledge_points"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[str] = mapped_column(String(64))
    chapter_order: Mapped[int | None] = mapped_column(Integer)
    chapter: Mapped[str] = mapped_column(String(255))
    learning_unit: Mapped[str | None] = mapped_column(String(255))
    node_type: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    difficulty: Mapped[str | None] = mapped_column(String(40))
    mastery_requirement: Mapped[str | None] = mapped_column(Text)
    teaching_scope: Mapped[str | None] = mapped_column(String(255))
    learning_objective: Mapped[str | None] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(40))
    raw_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class KnowledgePointVersionMapping(Base):
    __tablename__ = "knowledge_point_version_mappings"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('unchanged', 'substantive_change', 'split', 'merged')",
            name="ck_knowledge_point_version_mappings_decision",
        ),
        CheckConstraint(
            "source_content_version_id <> target_content_version_id",
            name="ck_knowledge_point_version_mappings_distinct_versions",
        ),
        UniqueConstraint(
            "source_content_version_id",
            "target_content_version_id",
            "source_knowledge_point_source_id",
            "target_knowledge_point_source_id",
            name="uq_knowledge_point_version_mappings_pair",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    target_content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="RESTRICT"), index=True
    )
    source_knowledge_point_source_id: Mapped[str] = mapped_column(String(64))
    target_knowledge_point_source_id: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(40))
    rule_version: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class KnowledgeRelation(Base):
    __tablename__ = "knowledge_relations"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[str] = mapped_column(String(64))
    from_knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE")
    )
    to_knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE")
    )
    relation_type: Mapped[str] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    review_status: Mapped[str] = mapped_column(String(40))


class LayeredContent(Base):
    __tablename__ = "layered_contents"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE")
    )
    source_id: Mapped[str] = mapped_column(String(64))
    knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE")
    )
    beginner_explanation: Mapped[str | None] = mapped_column(Text)
    reinforcement_explanation: Mapped[str | None] = mapped_column(Text)
    exam_extension: Mapped[str | None] = mapped_column(Text)
    guiding_questions: Mapped[str | None] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(40))


class TeachingContentBlock(Base):
    __tablename__ = "teaching_content_blocks"
    __table_args__ = (
        CheckConstraint(
            "block_type IN ("
            "'heading', 'paragraph', 'definition', 'bullet_list', "
            "'numbered_list', 'formula', 'example', 'exam_tip', "
            "'warning', 'image', 'table', 'summary'"
            ")",
            name="block_type",
        ),
        CheckConstraint("block_order >= 1", name="positive_block_order"),
        CheckConstraint(
            "review_status IN ('pending', 'approved', 'excluded')",
            name="review_status",
        ),
        UniqueConstraint(
            "content_version_id",
            "source_id",
            name="uq_teaching_content_blocks_version_source",
        ),
        UniqueConstraint(
            "content_version_id",
            "knowledge_point_id",
            "block_order",
            name="uq_teaching_content_blocks_point_order",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[str] = mapped_column(String(64))
    knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE"), index=True
    )
    block_order: Mapped[int] = mapped_column(Integer)
    block_type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str | None] = mapped_column(String(255))
    text: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON)
    asset_source_id: Mapped[str | None] = mapped_column(String(64))
    source_reference: Mapped[str] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(40))


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[str] = mapped_column(String(64))
    source_type: Mapped[str] = mapped_column(String(80))
    chapter: Mapped[str] = mapped_column(String(255))
    learning_unit: Mapped[str | None] = mapped_column(String(255))
    question_type: Mapped[str] = mapped_column(String(80))
    difficulty: Mapped[str | None] = mapped_column(String(40))
    audience: Mapped[str | None] = mapped_column(String(120))
    prompt: Mapped[str] = mapped_column(Text)
    options: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSON)
    standard_answer: Mapped[str | None] = mapped_column(Text)
    explanation: Mapped[str | None] = mapped_column(Text)
    answer_status: Mapped[str | None] = mapped_column(String(255))
    explanation_status: Mapped[str | None] = mapped_column(String(40))
    review_status: Mapped[str] = mapped_column(String(40))
    raw_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class QuestionKnowledgePoint(Base):
    __tablename__ = "question_knowledge_points"
    __table_args__ = (UniqueConstraint("question_id", "knowledge_point_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE")
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    weight: Mapped[float] = mapped_column(Float, default=1.0)


class Rubric(Base):
    __tablename__ = "rubrics"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE")
    )
    source_id: Mapped[str] = mapped_column(String(64))
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"))
    total_points: Mapped[float] = mapped_column(Float)
    scoring_points: Mapped[dict[str, Any] | list[Any] | str] = mapped_column(JSON)
    key_terms: Mapped[dict[str, Any] | list[Any] | str | None] = mapped_column(JSON)
    unacceptable_errors: Mapped[dict[str, Any] | list[Any] | str | None] = mapped_column(JSON)
    auto_scoring_advice: Mapped[str | None] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(40))


class QuestionGovernance(Base):
    __tablename__ = "question_governance"
    __table_args__ = (
        CheckConstraint(
            "review_difficulty_band IS NULL OR review_difficulty_band "
            "IN ('foundation', 'core', 'challenge')",
            name=conv("ck_question_governance_review_difficulty_band"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE")
    )
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), unique=True
    )
    standardized_type: Mapped[str] = mapped_column(String(80))
    auto_score_eligibility: Mapped[str] = mapped_column(String(80))
    scoring_limit: Mapped[str | None] = mapped_column(Text)
    source_governance_status: Mapped[str] = mapped_column(String(80))
    default_pool_eligible: Mapped[bool] = mapped_column(Boolean)
    review_difficulty_band: Mapped[str | None] = mapped_column(String(16))
    risk_note: Mapped[str | None] = mapped_column(Text)


class LearningStage(Base):
    __tablename__ = "learning_stages"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[str] = mapped_column(String(64))
    stage_order: Mapped[int] = mapped_column(Integer)
    chapter_order: Mapped[int | None] = mapped_column(Integer)
    chapter: Mapped[str] = mapped_column(String(255))
    section_title: Mapped[str | None] = mapped_column(String(255))
    difficulty_level: Mapped[str] = mapped_column(String(80))
    objective: Mapped[str] = mapped_column(Text)
    entrance_condition: Mapped[str | None] = mapped_column(Text)
    pass_condition: Mapped[str] = mapped_column(Text)
    failure_action: Mapped[str] = mapped_column(Text)
    fallback_target: Mapped[str | None] = mapped_column(Text)
    parameter_status: Mapped[str] = mapped_column(String(80))


class LearningStageKnowledgePoint(Base):
    __tablename__ = "learning_stage_knowledge_points"
    __table_args__ = (UniqueConstraint("stage_id", "knowledge_point_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE"), index=True
    )
    stage_id: Mapped[str] = mapped_column(
        ForeignKey("learning_stages.id", ondelete="CASCADE")
    )
    knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(Integer)


class StageBlueprint(Base):
    __tablename__ = "stage_blueprints"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE")
    )
    source_id: Mapped[str] = mapped_column(String(64))
    stage_id: Mapped[str] = mapped_column(
        ForeignKey("learning_stages.id", ondelete="CASCADE"), unique=True
    )
    question_count: Mapped[int] = mapped_column(Integer)
    question_type_mix: Mapped[str | None] = mapped_column(Text)
    difficulty_mix: Mapped[str | None] = mapped_column(Text)
    pass_line: Mapped[float] = mapped_column(Float)
    core_floor: Mapped[float | None] = mapped_column(Float)
    retest_opportunities: Mapped[int] = mapped_column(Integer, default=0)
    retest_policy: Mapped[str | None] = mapped_column(Text)
    review_knowledge_point_source_ids: Mapped[list[str]] = mapped_column(
        JSON, default=list
    )
    exclusion_rule: Mapped[str | None] = mapped_column(Text)
    available_question_count: Mapped[int] = mapped_column(Integer)
    parameter_status: Mapped[str] = mapped_column(String(80))


class RemediationRoute(Base):
    __tablename__ = "remediation_routes"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE")
    )
    source_id: Mapped[str] = mapped_column(String(64))
    knowledge_point_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_points.id", ondelete="CASCADE")
    )
    stage_id: Mapped[str] = mapped_column(ForeignKey("learning_stages.id", ondelete="CASCADE"))
    trigger_condition: Mapped[str] = mapped_column(Text)
    weakness_description: Mapped[str] = mapped_column(Text)
    steps: Mapped[str] = mapped_column(Text)
    practice_question_source_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    completion_standard: Mapped[str] = mapped_column(Text)
    retest_strategy: Mapped[str] = mapped_column(Text)
    fallback_knowledge_point_source_id: Mapped[str | None] = mapped_column(String(64))
    rule_status: Mapped[str] = mapped_column(String(80))


class ContentAsset(Base):
    __tablename__ = "content_assets"
    __table_args__ = (UniqueConstraint("content_version_id", "source_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    content_version_id: Mapped[str] = mapped_column(
        ForeignKey("content_versions.id", ondelete="CASCADE")
    )
    source_id: Mapped[str] = mapped_column(String(64))
    asset_scope: Mapped[str] = mapped_column(String(40))
    knowledge_point_source_id: Mapped[str | None] = mapped_column(String(64))
    question_source_id: Mapped[str | None] = mapped_column(String(64))
    asset_type: Mapped[str] = mapped_column(String(80))
    primary_relative_path: Mapped[str | None] = mapped_column(Text)
    supplemental_relative_path: Mapped[str | None] = mapped_column(Text)
    hash_manifest: Mapped[str | None] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(80))
