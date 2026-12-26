from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=36)
    content_version_id: str = Field(min_length=1, max_length=36)
    learning_path_id: str | None = Field(default=None, max_length=36)
    stage_source_id: str | None = Field(default=None, max_length=64)
    current_chapter: str | None = Field(default=None, max_length=255)


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    course_id: str
    content_version_id: str
    course_path_binding_id: str | None = None
    learning_path_id: str | None
    stage_source_id: str | None
    current_chapter: str | None
    last_position: dict[str, Any]
    status: str
    started_at: datetime


class LearningStageOverviewRead(BaseModel):
    source_id: str
    stage_order: int
    chapter_order: int | None
    chapter: str
    difficulty_level: str
    objective: str
    question_count: int
    retest_opportunities: int
    attempts_used: int
    latest_passed: bool | None
    retests_remaining: int = Field(ge=0)


class LearningContinueTargetRead(BaseModel):
    path_type: str
    stage_source_id: str | None
    knowledge_point_source_id: str | None
    url: str


class LearningChapterOverviewRead(BaseModel):
    chapter_order: int | None
    chapter: str
    stage_source_ids: list[str]
    knowledge_point_count: int


class LearningNextActionRead(BaseModel):
    kind: Literal["resume", "review", "remediate", "continue", "next", "start_first"]
    title: str
    reason: str
    target_url: str


class LessonPracticeEvidenceRead(BaseModel):
    knowledge_point_source_id: str
    title: str
    target_url: str
    completed_count: int
    independent_transfer_count: int
    delayed_review_count: int
    path_type: str = "beginner"
    content_version_label: str = ""


class LearningOverviewRead(BaseModel):
    course_id: str
    course_code: str
    course_title: str
    content_version_id: str
    content_version_label: str
    teacher_review_status: Literal["pending", "approved"] | None = None
    exam_408_teacher_review_status: Literal["pending", "approved"] | None = None
    access_mode: Literal["published", "preview"]
    learning_access_mode: Literal[
        "public",
        "teacher_review_online",
        "review_qa",
        "content_under_review",
    ] = "public"
    available_paths: list[str]
    selected_learning_goal: str
    continue_target: LearningContinueTargetRead | None
    chapters: list[LearningChapterOverviewRead]
    stages: list[LearningStageOverviewRead]
    next_action: LearningNextActionRead | None = None


class LearningRecordSummaryRead(BaseModel):
    stage_count: int = Field(ge=0)
    passed_stage_count: int = Field(ge=0)
    attempt_count: int = Field(ge=0)
    final_diagnosis_attempt_count: int = Field(default=0, ge=0)
    chapter_practice_attempt_count: int = Field(default=0, ge=0)
    evidenced_knowledge_point_count: int = Field(ge=0)
    open_wrong_question_count: int = Field(ge=0)


class LearningRecordChapterRead(BaseModel):
    chapter_order: int | None
    chapter: str
    knowledge_point_count: int = Field(ge=0)
    evidenced_knowledge_point_count: int = Field(ge=0)
    average_mastery: float | None = Field(default=None, ge=0, le=1)
    attempt_count: int = Field(ge=0)
    latest_score: float | None = Field(default=None, ge=0, le=1)
    weak_point_count: int = Field(ge=0)


class LearningRecordStageRead(BaseModel):
    source_id: str
    stage_order: int
    chapter: str
    objective: str
    attempts_used: int = Field(ge=0)
    latest_score: float | None
    latest_passed: bool | None
    status: Literal[
        "not_started",
        "in_progress",
        "needs_remediation",
        "exhausted",
        "passed",
    ]
    completed_at: datetime | None


class LearningNextTaskRead(BaseModel):
    kind: Literal[
        "resume_stage",
        "review_weak_point",
        "start_stage",
        "consolidate_point",
        "review_route",
    ]
    title: str
    reason: str
    target_url: str


class LearningRecordWeakPointRead(BaseModel):
    knowledge_point_source_id: str
    knowledge_point_name: str
    chapter: str
    difficulty: str | None
    open_wrong_question_count: int = Field(ge=1)
    total_error_count: int = Field(ge=1)
    mastery: float | None = Field(default=None, ge=0, le=1)
    target_url: str
    recommendation: str


class LearningRecordRead(BaseModel):
    course_id: str
    course_title: str
    content_version_id: str
    content_version_label: str
    summary: LearningRecordSummaryRead
    chapters: list[LearningRecordChapterRead] = Field(default_factory=list)
    stages: list[LearningRecordStageRead]
    weak_points: list[LearningRecordWeakPointRead] = Field(default_factory=list)
    next_tasks: list[LearningNextTaskRead] = Field(min_length=1, max_length=3)
    next_action: LearningNextActionRead | None = None
    lesson_practice: list[LessonPracticeEvidenceRead] = Field(default_factory=list)
    algorithm_version: Literal["learning-record-v1", "learning-record-v2", "learning-record-v3"]


class LearningReviewScheduleItemRead(BaseModel):
    course_id: str
    course_title: str
    content_version_label: str
    content_version_is_current: bool
    knowledge_point_source_id: str
    title: str
    due_at: datetime
    interval_days: int = Field(ge=1)
    target_url: str | None = None
    unavailable_reason_code: Literal["target_version_not_current"] | None = None


class LearningReviewScheduleListRead(BaseModel):
    items: list[LearningReviewScheduleItemRead]
    algorithm_version: Literal["review-ladder-v1"]


class LearningHistoryAttemptRead(BaseModel):
    detail_url: str
    stage_source_id: str
    path_type: str
    chapter: str
    status: Literal["in_progress", "completed"]
    content_version_id: str
    content_version_label: str
    content_version_is_current: bool
    attempt_number: int = Field(ge=1)
    question_count: int = Field(ge=0)
    score: float | None
    passed: bool | None
    weak_chapters: list[str] = Field(default_factory=list)
    completed_at: datetime | None


class LearningHistoryRead(BaseModel):
    course_id: str
    course_title: str
    current_content_version_id: str
    current_content_version_label: str
    attempts: list[LearningHistoryAttemptRead]
    algorithm_version: Literal["learning-history-v1"]


class WrongBookItemRead(BaseModel):
    entry_id: str
    question_source_id: str
    path_type: str
    chapter: str
    question_type: str
    knowledge_point_source_ids: list[str]
    knowledge_point_names: list[str]
    prompt: str
    options: Any
    response: Any
    standard_answer: str | None
    explanation: str | None
    error_count: int
    status: str
    last_error_reason: str | None
    content_version_label: str
    content_version_is_current: bool
    target_url: str | None


class WrongBookListRead(BaseModel):
    course_id: str
    items: list[WrongBookItemRead]


class FinalReviewDiagnosisRead(BaseModel):
    status: Literal["needs_diagnosis", "in_progress", "ready"]
    required_stage_count: int = Field(ge=1)
    completed_stage_count: int = Field(ge=0)


class FinalReviewV3DiagnosisRead(BaseModel):
    status: Literal["needs_diagnosis", "in_progress", "awaiting_review", "ready"]
    required_stage_count: int = Field(ge=1)
    completed_stage_count: int = Field(ge=0)


class FinalReviewAnchorRead(BaseModel):
    stage_source_id: str
    stage_order: int
    chapter: str
    objective: str
    status: Literal[
        "not_started",
        "in_progress",
        "needs_remediation",
        "exhausted",
        "passed",
    ]
    latest_score: float | None


class FinalReviewActionRead(BaseModel):
    kind: Literal[
        "start_diagnosis",
        "resume_diagnosis",
        "review_weak_point",
        "prepare_retest",
        "continue_stage",
        "consolidate_point",
        "review_route",
    ]
    title: str
    reason: str
    target_url: str
    stage_source_id: str | None


class FinalReviewChapterPracticeRead(BaseModel):
    chapter_order: int = Field(ge=1)
    chapter: str
    available_question_count: int = Field(ge=0)
    minimum_question_count: int = Field(default=20, ge=20)
    difficulty_counts: dict[str, int] | None = None
    review_band_counts: dict[str, int] | None = None
    available: bool


class FinalReviewRead(BaseModel):
    course_id: str
    course_title: str
    content_version_id: str
    content_version_label: str
    diagnosis: FinalReviewDiagnosisRead
    anchors: list[FinalReviewAnchorRead] = Field(min_length=1)
    actions: list[FinalReviewActionRead] = Field(min_length=1, max_length=3)
    practice_chapters: list[FinalReviewChapterPracticeRead] = Field(default_factory=list)
    diagnostic_question_count: int | None = Field(default=None, ge=1)
    estimated_minutes: int | None = Field(default=None, ge=1)
    algorithm_version: Literal["final-review-v1", "final-review-v2", "final-review-v3"]


class FinalReviewLegacyChapterPracticeRead(BaseModel):
    chapter_order: int = Field(ge=1)
    chapter: str
    available_question_count: int = Field(ge=0)
    minimum_question_count: int = Field(default=20, ge=20)
    difficulty_counts: dict[str, int]
    available: bool


class FinalReviewV3ChapterPracticeRead(BaseModel):
    chapter_order: int = Field(ge=1)
    chapter: str
    available_question_count: int = Field(ge=0)
    minimum_question_count: int = Field(default=20, ge=20)
    review_band_counts: dict[str, int]
    available: bool


class FinalReviewLegacyRead(BaseModel):
    course_id: str
    course_title: str
    content_version_id: str
    content_version_label: str
    diagnosis: FinalReviewDiagnosisRead
    anchors: list[FinalReviewAnchorRead] = Field(min_length=1)
    actions: list[FinalReviewActionRead] = Field(min_length=1, max_length=3)
    practice_chapters: list[FinalReviewLegacyChapterPracticeRead] = Field(default_factory=list)
    algorithm_version: Literal["final-review-v1", "final-review-v2"]


class FinalReviewV3Read(BaseModel):
    course_id: str
    course_title: str
    content_version_id: str
    content_version_label: str
    diagnosis: FinalReviewV3DiagnosisRead
    anchors: list[FinalReviewAnchorRead] = Field(min_length=1)
    actions: list[FinalReviewActionRead] = Field(max_length=3)
    practice_chapters: list[FinalReviewV3ChapterPracticeRead] = Field(default_factory=list)
    diagnostic_question_count: int = Field(ge=1)
    estimated_minutes: int = Field(ge=1)
    algorithm_version: Literal["final-review-v3"]

    @model_validator(mode="after")
    def _require_actions_after_authoritative_completion(self) -> FinalReviewV3Read:
        if self.diagnosis.status == "awaiting_review":
            if self.actions:
                raise ValueError("final_review_v3_actions_forbidden_while_awaiting")
            return self
        if not self.actions:
            raise ValueError("final_review_v3_actions_required")
        return self


class Exam408PointRead(BaseModel):
    source_id: str
    name: str
    target_url: str


class Exam408StageRead(BaseModel):
    source_id: str
    stage_order: int
    chapter_order: int = Field(ge=1)
    chapter: str
    section_title: str | None
    objective: str
    question_count: int
    points: list[Exam408PointRead]


class Exam408PastExamIndexEntry(BaseModel):
    number: int
    question_type: Literal["single_choice", "comprehensive"]
    source_url: str
    source_id: str | None = None
    learning_url: str | None = None
    answer_verification_status: Literal["verified", "disputed"] | None = None


class Exam408PastExamYearRead(BaseModel):
    year: int
    source_url: str
    questions: list[Exam408PastExamIndexEntry]
    available_count: int


class Exam408Read(BaseModel):
    course_id: str
    course_title: str
    content_version_id: str
    course_path_binding_id: str | None = None
    content_version_label: str
    access_mode: Literal["public", "teacher_review_online"]
    prompt_family: Literal["exam-408-isolated-v1"]
    algorithm_version: Literal["exam-408-v1"]
    stages: list[Exam408StageRead] = Field(min_length=1)
    past_exam_index: list[Exam408PastExamYearRead] = Field(default_factory=list)


class RoadmapPointRead(BaseModel):
    source_id: str
    name: str
    learning_unit: str | None
    position: int
    learning_state: Literal["not_started", "current"]


class RoadmapSegmentRead(BaseModel):
    key: str
    title: str
    points: list[RoadmapPointRead]


class RoadmapEdgeRead(BaseModel):
    source_id: str
    from_source_id: str
    to_source_id: str
    kind: Literal["formal", "recommended", "contains", "confusable"]


class StageNeighborRead(BaseModel):
    source_id: str
    chapter: str
    objective: str


class StageRoadmapRead(BaseModel):
    course_id: str
    content_version_id: str
    course_path_binding_id: str | None = None
    stage: LearningStageOverviewRead
    algorithm_version: str
    ordered_source_ids: list[str]
    segments: list[RoadmapSegmentRead]
    edges: list[RoadmapEdgeRead]
    previous_stage: StageNeighborRead | None
    next_stage: StageNeighborRead | None


class KnowledgePointNeighborRead(BaseModel):
    source_id: str
    name: str


class KnowledgePointPrerequisiteRead(BaseModel):
    source_id: str
    name: str
    stage_source_id: str
    explanation: str | None


class KnowledgePointLessonNeighborRead(BaseModel):
    stage_source_id: str
    point_source_id: str
    name: str


class KnowledgePointLearningOrderRead(BaseModel):
    required_predecessors: list[KnowledgePointNeighborRead]
    recommended_predecessor: KnowledgePointNeighborRead | None


class ConfusablePointRead(BaseModel):
    source_id: str
    relation_source_id: str
    name: str
    core_difference: str
    current_point_explanation: str
    counterpart_explanation: str
    judgment_tip: str
    source_reference: str
    comparison_version: str


class TeachingContentBlockRead(BaseModel):
    source_id: str
    block_order: int
    block_type: Literal[
        "heading",
        "paragraph",
        "definition",
        "bullet_list",
        "numbered_list",
        "formula",
        "example",
        "exam_tip",
        "warning",
        "image",
        "table",
        "summary",
    ]
    title: str | None
    text: str | None
    payload: dict[str, Any] | list[Any] | None
    asset_source_id: str | None
    asset_url: str | None
    source_reference: str


class PastExamVerificationSourceRead(BaseModel):
    publisher: str
    url: str
    accessed_at: str
    content_sha256: str


class PastExamOriginalExplanationRead(BaseModel):
    answer_logic: str
    decision_rule: str
    option_analysis: dict[str, str]


class PastExamTransferQuestionRead(BaseModel):
    prompt: str
    options: dict[str, str]
    standard_answer: str
    explanation: str


class PastExamPromptBlockRead(BaseModel):
    kind: Literal["paragraph", "table", "code", "image"]
    text: str | None = None
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    asset_source_id: str | None = None
    asset_sha256: str | None = None
    asset_url: str | None = None
    semantic_description: str | None = Field(default=None, max_length=8000)
    semantic_review_status: Literal["pending", "passed"] | None = None


class PastExamSubquestionRead(BaseModel):
    number: int = Field(ge=1)
    prompt: str
    label: str | None = None
    reference_answer: str
    checkpoints: list[str] = Field(min_length=1)


class PastExamMaterialSourceRead(BaseModel):
    title: str
    role: Literal["question", "answer"]
    document_sha256: str
    document_page_count: int = Field(ge=1)
    pages: list[int] = Field(min_length=1)


class PastExamQuestionRead(BaseModel):
    source_id: str
    year: int = Field(ge=2009, le=2026)
    exam_question_number: int = Field(ge=1)
    question_type: Literal["single_choice", "comprehensive"] = "single_choice"
    answer_verification_status: Literal["verified", "disputed"] = "verified"
    answer_candidates: list[str] = Field(default_factory=list)
    prompt: str
    options: dict[str, str]
    standard_answer: str
    capability_tags: list[str]
    question_sha256: str
    verification_sources: list[PastExamVerificationSourceRead] = Field(default_factory=list)
    provenance_kind: Literal["public_sources", "supplied_documents"] = "public_sources"
    material_sources: list[PastExamMaterialSourceRead] = Field(default_factory=list)
    prompt_blocks: list[PastExamPromptBlockRead] = Field(default_factory=list)
    subquestions: list[PastExamSubquestionRead] = Field(default_factory=list)
    version_note: str | None = None
    review_positions: list[dict[str, Any]] = Field(default_factory=list)
    original_explanation: PastExamOriginalExplanationRead
    original_transfer_question: PastExamTransferQuestionRead | None = None


class PracticeReviewExplanationRead(BaseModel):
    answer_logic: str
    option_analysis: dict[str, str]


class PracticeReviewQuestionRead(BaseModel):
    source_id: str
    difficulty: str
    prompt: str
    options: dict[str, str]
    standard_answer: str
    misconception_tags: list[str]
    original_explanation: PracticeReviewExplanationRead


class CourseReviewQuestionRead(BaseModel):
    source_id: str
    source_type: str
    question_type: str
    prompt: str
    options: dict[str, str]
    option_text: str | None = None
    standard_answer: str | None
    explanation: str | None


class KnowledgePointNavigationRead(BaseModel):
    course_id: str
    content_version_id: str
    course_path_binding_id: str | None = None
    content_version_label: str
    teacher_review_status: Literal["pending", "approved"] | None = None
    access_mode: Literal["public", "teacher_review_online", "review_qa"] = "public"
    stage_source_id: str
    source_id: str
    name: str
    aliases: list[str]
    chapter: str
    learning_unit: str | None
    position: int
    source_reference: str
    learning_objective: str | None
    mastery_requirement: str | None
    teaching_scope: str | None
    beginner_explanation: str | None
    reinforcement_explanation: str | None
    exam_extension: str | None
    teaching_blocks: list[TeachingContentBlockRead] = Field(default_factory=list)
    prerequisites: list[KnowledgePointPrerequisiteRead] = Field(default_factory=list)
    past_exam_questions: list[PastExamQuestionRead] = Field(default_factory=list)
    review_practice_questions: list[PracticeReviewQuestionRead] = Field(default_factory=list)
    review_course_questions: list[CourseReviewQuestionRead] = Field(default_factory=list)
    learning_order: KnowledgePointLearningOrderRead
    confusable_points: list[ConfusablePointRead]
    previous_point: KnowledgePointNeighborRead | None
    next_point: KnowledgePointNeighborRead | None
    previous_lesson: KnowledgePointLessonNeighborRead | None = None
    next_lesson: KnowledgePointLessonNeighborRead | None = None


class LearningPositionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=36)
    content_version_id: str = Field(min_length=1, max_length=36)
    course_path_binding_id: str | None = Field(default=None, max_length=36)
    path_type: Literal["beginner", "final_review", "exam_408"]
    stage_source_id: str = Field(min_length=1, max_length=64)
    knowledge_point_source_id: str = Field(min_length=1, max_length=64)
    client_event_id: str = Field(min_length=1, max_length=120)


class LearningPositionRead(BaseModel):
    path_id: str
    event_id: str
    path_type: str
    stage_source_id: str
    knowledge_point_source_id: str
    target_url: str
    algorithm_version: str


class AttemptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: str = Field(min_length=1, max_length=120)
    stage_attempt_id: str = Field(min_length=1, max_length=36)
    question_source_id: str = Field(min_length=1, max_length=64)
    response: Annotated[str, Field(min_length=1, max_length=8000)] | int | bool
    confidence: float | None = Field(default=None, ge=0, le=1)


class MasteryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    knowledge_point_source_id: str
    mastery: float
    evidence_count: int
    algorithm_version: str
    updated_at: datetime


class AttemptRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    client_event_id: str
    question_source_id: str
    correct: bool | None
    score: float | None
    confidence: float | None
    scoring_method: str
    scoring_version: str
    review_status: str
    mastery: list[MasteryRead]


class StageAssemblyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=36)
    stage_source_id: str = Field(min_length=1, max_length=64)
    chapter_order: int | None = Field(default=None, ge=1)
    question_count: int | None = Field(default=None, ge=20)
    client_request_id: UUID | None = None


class StageAssemblyResponse(BaseModel):
    stage_attempt_id: str
    attempt_number: int
    blueprint_source_id: str
    question_count: int
    question_source_ids: list[str]
    random_seed: int
    excluded_source_ids: list[str]
    type_group_counts: dict[str, int] | None = None
    standardized_type_counts: dict[str, int] | None = None
    review_band_counts: dict[str, int] | None = None
    estimated_minutes: int | None = Field(default=None, ge=1)
    composition_digest: str | None = Field(default=None, min_length=64, max_length=64)
    candidate_pool_identity: dict[str, str] | None = None


class StageAssetRead(BaseModel):
    source_id: str
    asset_type: str
    variants: list[Literal["primary", "supplemental"]]


class StageQuestionRead(BaseModel):
    source_id: str
    question_type: str
    difficulty: str | None
    prompt: str
    options: Any
    response: Any = None
    review_status: str
    score: float | None
    correct: bool | None
    standard_answer: str | None = None
    explanation: str | None = None
    assets: list[StageAssetRead]


class StageAttemptDetailRead(BaseModel):
    stage_attempt_id: str
    stage_source_id: str
    blueprint_source_id: str | None = None
    content_version_id: str
    content_version_label: str
    content_version_is_current: bool
    attempt_number: int
    question_count: int
    questions: list[StageQuestionRead]
    score: float | None
    core_score: float | None
    passed: bool | None
    weak_knowledge_point_source_ids: list[str]
    weak_chapters: list[str] = Field(default_factory=list)
    completed_at: datetime | None


class StageEvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=36)
    stage_attempt_id: str = Field(min_length=1, max_length=36)


class WeaknessEvidenceRead(BaseModel):
    knowledge_point_source_id: str
    weighted_average_score: float = Field(ge=0, le=1)
    evidence_count: int = Field(ge=1)
    below_weakness_line_count: int = Field(ge=0)


class StageEvaluationResponse(BaseModel):
    score: float
    core_score: float | None
    passed: bool
    weak_knowledge_point_source_ids: list[str]
    weakness_evidence: list[WeaknessEvidenceRead]
    evaluation_version: str
    retests_remaining: int = Field(ge=0)


class RemediationRouteRead(BaseModel):
    source_id: str
    knowledge_point_source_id: str
    knowledge_point_name: str
    weakness_description: str
    steps: str
    completion_standard: str
    retest_strategy: str
    evidence: WeaknessEvidenceRead | None


class RemediationPlanRead(BaseModel):
    stage_attempt_id: str
    stage_source_id: str
    fallback_action: str
    weak_knowledge_point_source_ids: list[str]
    routes: list[RemediationRouteRead]
    acknowledged: bool


class RemediationComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_event_id: str = Field(min_length=1, max_length=120)


class RemediationCompletionRead(BaseModel):
    event_id: str
    stage_attempt_id: str
    status: Literal["completed"]


class TeacherCourseRead(BaseModel):
    course_id: str
    course_code: str
    course_title: str
    current_content_version_label: str | None
    pending_mastery_inheritance_reviews: int


class TeacherInboxItemRead(BaseModel):
    course_id: str
    course_code: str
    course_title: str
    current_content_version_label: str | None
    kind: Literal[
        "mastery_inheritance_review",
        "student_recheck_assignment",
        "content_revision_handoff",
        "question_grading_review",
    ]
    pending_count: int = Field(ge=1)


class QuestionGradingReviewRead(BaseModel):
    question_attempt_id: str
    course_id: str
    stage_attempt_id: str
    content_version_id: str
    stage_source_id: str | None
    question_source_id: str
    prompt: str
    response: Any
    rubric_points: Any
    provisional_score: float = Field(ge=0, le=1)
    feedback_codes: list[str]
    scoring_version: str


class QuestionGradingReviewPageRead(BaseModel):
    items: list[QuestionGradingReviewRead]
    next_cursor: str | None = Field(default=None, min_length=1)


class QuestionGradingReviewResolve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve_score", "override_score"]
    final_score: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1, max_length=4000)
    request_id: str = Field(min_length=1, max_length=120)


class TeacherCohortStatItemRead(BaseModel):
    cohort_code: str | None
    enrolled_count: int = Field(ge=1)


class TeacherCohortStatsRead(BaseModel):
    course_id: str
    total_active_enrollments: int = Field(ge=0)
    cohorts: list[TeacherCohortStatItemRead]


class MasteryInheritanceReviewRead(BaseModel):
    review_key: str
    course_id: str
    source_content_version_id: str
    source_content_version_label: str
    target_content_version_id: str
    target_content_version_label: str
    source_knowledge_point_source_id: str | None
    target_knowledge_point_source_id: str
    target_knowledge_point_name: str
    reason_code: str
    rule_version: str
    affected_learner_count: int = Field(ge=1)


class MasteryInheritanceReviewAcknowledgement(BaseModel):
    review_key: str
    status: Literal["acknowledged"]
    reviewed_at: datetime


class MasteryInheritanceReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=36)
    note: str | None = Field(default=None, max_length=1_000)


class MasteryInheritanceReviewDispositionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=36)
    client_event_id: str = Field(min_length=1, max_length=120)
    action: Literal["none", "student_recheck", "content_revision"]
    note: str | None = Field(default=None, max_length=1_000)
    supersedes_disposition_id: str | None = Field(default=None, max_length=36)


class MasteryInheritanceReviewDispositionRead(BaseModel):
    id: str
    review_key: str
    course_id: str
    action: Literal["none", "student_recheck", "content_revision"]
    note: str | None
    supersedes_disposition_id: str | None
    decided_at: datetime


class MasteryInheritanceRecheckAssignmentSummaryRead(BaseModel):
    due_at: datetime
    eligible_learner_count: int = Field(ge=0)
    assigned_learner_count: int = Field(ge=0)
    completed_learner_count: int = Field(ge=0)
    cancelled_learner_count: int = Field(ge=0)
    cancellation_reason_codes: list[Literal["disposition_superseded", "target_version_not_current"]]


class MasteryInheritanceReviewDispositionHistoryEntryRead(BaseModel):
    action: Literal["none", "student_recheck", "content_revision"]
    note: str | None
    status: Literal["current", "superseded"]
    decided_at: datetime
    recheck_assignment: MasteryInheritanceRecheckAssignmentSummaryRead | None


class MasteryInheritanceReviewDispositionHistoryRead(BaseModel):
    review_key: str
    source_content_version_label: str
    target_content_version_label: str
    target_knowledge_point_name: str
    reason_code: str
    dispositions: list[MasteryInheritanceReviewDispositionHistoryEntryRead]


class MasteryInheritanceContentRevisionHandoffRead(BaseModel):
    review_key: str
    course_id: str
    source_content_version_id: str
    source_content_version_label: str
    revision_base_content_version_id: str
    revision_base_content_version_label: str
    source_knowledge_point_source_id: str | None
    target_knowledge_point_source_id: str
    target_knowledge_point_name: str
    reason_code: str
    rule_version: str
    note: str | None
    decided_at: datetime
    status: Literal["ready_for_source_package", "stale_target_not_current"]


class MasteryInheritanceRecheckAssignmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=36)
    disposition_id: str = Field(min_length=1, max_length=36)
    client_event_id: str = Field(min_length=1, max_length=120)
    due_at: datetime


class MasteryInheritanceRecheckAssignmentRunRead(BaseModel):
    id: str
    review_key: str
    disposition_id: str
    course_id: str
    target_content_version_id: str
    target_knowledge_point_source_id: str
    stage_source_id: str
    due_at: datetime
    status: Literal["assigned"]
    eligible_learner_count: int = Field(ge=0)
    assigned_learner_count: int = Field(ge=0)
    created_at: datetime


class StudentRecheckAssignmentRead(BaseModel):
    course_id: str
    course_title: str
    content_version_label: str
    knowledge_point_name: str
    due_at: datetime
    status: Literal["assigned", "completed", "cancelled"]
    target_url: str | None
    cancellation_reason_code: Literal["disposition_superseded", "target_version_not_current"] | None


class TeacherStudentRecheckPlanRead(BaseModel):
    review_key: str
    disposition_id: str
    source_content_version_label: str
    target_content_version_label: str
    target_knowledge_point_name: str
    reason_code: str
    eligible_learner_count: int = Field(ge=0)
    assigned_learner_count: int = Field(ge=0)
    completed_learner_count: int = Field(ge=0)
    cancelled_learner_count: int = Field(ge=0)
    due_at: datetime | None
    status: Literal["ready_to_assign", "assigned", "unavailable"]
