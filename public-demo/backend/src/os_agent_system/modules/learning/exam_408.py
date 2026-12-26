from __future__ import annotations

from collections.abc import Sequence
from urllib.parse import urlencode

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.access import learning_path_access_mode
from os_agent_system.modules.content.exam_materials import (
    SUPPLIED_EXAM_SOURCE_TYPE,
    exam_408_question_numbers,
)
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentVersion,
    Course,
    KnowledgePoint,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionKnowledgePoint,
    StageBlueprint,
)
from os_agent_system.modules.learning.navigation import _verified_past_exam_question
from os_agent_system.modules.learning.schemas import (
    Exam408PastExamIndexEntry,
    Exam408PastExamYearRead,
    Exam408PointRead,
    Exam408Read,
    Exam408StageRead,
)

EXAM_408_ALGORITHM_VERSION = "exam-408-v1"
EXAM_408_PROMPT_FAMILY = "exam-408-isolated-v1"
EXAM_408_AUDIENCE_MARKER = "408"


def _past_exam_index(
    db: Session,
    content_version_id: str,
    stages: list[Exam408StageRead],
) -> list[Exam408PastExamYearRead]:
    """Index the 2009-2026 window; an external link is not local coverage.

    Numbering was checked against each year's public index on 2026-10-02.
    Comprehensive numbering is 46/47 in 2016 and 43/44 in 2019.
    Only items accepted by the existing lesson verifier and mapped to an
    accessible point get a local learning link. No answers enter this index.
    """
    point_urls = {point.source_id: point.target_url for stage in stages for point in stage.points}
    rows = db.execute(
        select(Question, KnowledgePoint.source_id)
        .join(QuestionKnowledgePoint, QuestionKnowledgePoint.question_id == Question.id)
        .join(KnowledgePoint, KnowledgePoint.id == QuestionKnowledgePoint.knowledge_point_id)
        .where(
            Question.content_version_id == content_version_id,
            KnowledgePoint.content_version_id == content_version_id,
            KnowledgePoint.source_id.in_(point_urls),
            Question.source_type.in_({"公开统考真题", SUPPLIED_EXAM_SOURCE_TYPE}),
            Question.review_status == "approved",
        )
        .order_by(Question.source_id, KnowledgePoint.source_id)
    ).tuples()
    figure_hashes = {
        (asset.knowledge_point_source_id, asset.source_id): asset.hash_manifest
        for asset in db.scalars(
            select(ContentAsset).where(
                ContentAsset.content_version_id == content_version_id,
                ContentAsset.asset_scope == "knowledge_point",
                ContentAsset.knowledge_point_source_id.in_(point_urls),
                ContentAsset.review_status == "approved",
            )
        )
    }
    available: dict[tuple[int, int], tuple[str, str, str]] = {}
    for question, point_id in rows:
        verified = _verified_past_exam_question(question)
        if verified is not None and any(
            figure_hashes.get((point_id, block.asset_source_id or "")) != block.asset_sha256
            for block in verified.prompt_blocks
            if block.kind == "image"
        ):
            continue
        if verified is not None:
            available.setdefault(
                (verified.year, verified.exam_question_number),
                (
                    verified.source_id,
                    f"{point_urls[point_id]}#past-exam-{verified.source_id}",
                    verified.answer_verification_status,
                ),
            )
    years: list[Exam408PastExamYearRead] = []
    for year in range(2026, 2008, -1):
        source_url = f"https://csgraduates.com/study_methods/408quiz/{year}/"
        questions: list[Exam408PastExamIndexEntry] = []
        for number in exam_408_question_numbers(year):
            local = available.get((year, number))
            questions.append(
                Exam408PastExamIndexEntry(
                    number=number,
                    question_type="single_choice" if number < 40 else "comprehensive",
                    source_url=f"{source_url}#{number}",
                    source_id=local[0] if local else None,
                    learning_url=local[1] if local else None,
                    answer_verification_status=local[2] if local else None,
                )
            )
        years.append(
            Exam408PastExamYearRead(
                year=year,
                source_url=source_url,
                questions=questions,
                available_count=sum(q.learning_url is not None for q in questions),
            )
        )
    return years


def question_serves_exam_408(audience: str | None) -> bool:
    return EXAM_408_AUDIENCE_MARKER in (audience or "")


def question_serves_course_path(audience: str | None) -> bool:
    if audience is None or not audience.strip():
        return True
    return "课程巩固" in audience or "零基础" in audience


def question_fits_learning_path(
    audience: str | None,
    path_type: str,
) -> bool:
    if path_type == "exam_408":
        return question_serves_exam_408(audience)
    return question_serves_course_path(audience)


def derive_exam_408_stage_source_ids(
    db: Session,
    content_version_id: str,
) -> tuple[str, ...]:
    extension_stage_ids = select(LearningStage.source_id).where(
        LearningStage.content_version_id == content_version_id,
        LearningStage.parameter_status == "approved",
        LearningStage.id.in_(
            select(LearningStageKnowledgePoint.stage_id)
            .join(
                KnowledgePoint,
                KnowledgePoint.id == LearningStageKnowledgePoint.knowledge_point_id,
            )
            .join(
                LayeredContent,
                LayeredContent.knowledge_point_id == KnowledgePoint.id,
            )
            .where(
                LearningStageKnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.review_status == "approved",
                LayeredContent.content_version_id == content_version_id,
                LayeredContent.review_status == "approved",
                LayeredContent.exam_extension.is_not(None),
                LayeredContent.exam_extension != "",
            )
        ),
    )
    audience_stage_ids = select(LearningStage.source_id).where(
        LearningStage.content_version_id == content_version_id,
        LearningStage.parameter_status == "approved",
        LearningStage.id.in_(
            select(LearningStageKnowledgePoint.stage_id)
            .join(
                KnowledgePoint,
                KnowledgePoint.id == LearningStageKnowledgePoint.knowledge_point_id,
            )
            .join(
                QuestionKnowledgePoint,
                QuestionKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
            )
            .join(Question, Question.id == QuestionKnowledgePoint.question_id)
            .where(
                LearningStageKnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.review_status == "approved",
                Question.content_version_id == content_version_id,
                Question.review_status == "approved",
                Question.audience.ilike("%408%"),
            )
        ),
    )
    return tuple(
        db.scalars(
            select(LearningStage.source_id)
            .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
            .where(
                LearningStage.content_version_id == content_version_id,
                LearningStage.parameter_status == "approved",
                StageBlueprint.content_version_id == content_version_id,
                StageBlueprint.parameter_status == "approved",
                or_(
                    LearningStage.source_id.in_(extension_stage_ids),
                    LearningStage.source_id.in_(audience_stage_ids),
                ),
            )
            .order_by(LearningStage.stage_order, LearningStage.source_id)
        ).all()
    )


def resolve_exam_408_stage_source_ids(
    db: Session,
    content_version_id: str,
    configured: Sequence[str],
) -> tuple[str, ...]:
    derived = derive_exam_408_stage_source_ids(db, content_version_id)
    if configured and tuple(configured) != derived:
        configured_set = set(configured)
        derived_set = set(derived)
        raise Exam408ScopeIncomplete(
            available_stages=len(configured_set & derived_set),
            required_stages=len(derived) or len(configured),
        )
    return derived


class Exam408Unavailable(ValueError):
    def __init__(self) -> None:
        super().__init__("exam_408_unavailable")


class Exam408ScopeIncomplete(ValueError):
    def __init__(self, available_stages: int, required_stages: int) -> None:
        self.available_stages = available_stages
        self.required_stages = required_stages
        super().__init__("exam_408_scope_incomplete")


def exam_408_point_url(
    *,
    point_source_id: str,
    course_id: str,
    stage_source_id: str,
) -> str:
    query = urlencode(
        {
            "courseId": course_id,
            "stageId": stage_source_id,
            "pathType": "exam_408",
        }
    )
    return f"/learn/points/{point_source_id}?{query}"


def load_exam_408(
    db: Session,
    *,
    course: Course,
    content_version: ContentVersion,
    stage_source_ids: tuple[str, ...],
) -> Exam408Read:
    if not stage_source_ids:
        raise Exam408Unavailable()

    stage_rows = list(
        db.execute(
            select(LearningStage, StageBlueprint)
            .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
            .where(
                LearningStage.content_version_id == content_version.id,
                LearningStage.parameter_status == "approved",
                StageBlueprint.content_version_id == content_version.id,
                StageBlueprint.parameter_status == "approved",
                LearningStage.source_id.in_(stage_source_ids),
            )
            .order_by(LearningStage.stage_order, LearningStage.source_id)
        ).tuples()
    )
    found_ids = {stage.source_id for stage, _ in stage_rows}
    if len(found_ids) != len(stage_source_ids):
        raise Exam408ScopeIncomplete(
            available_stages=len(found_ids),
            required_stages=len(stage_source_ids),
        )

    stages: list[Exam408StageRead] = []
    for stage, blueprint in stage_rows:
        point_rows = list(
            db.scalars(
                select(KnowledgePoint)
                .join(
                    LearningStageKnowledgePoint,
                    LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
                )
                .where(
                    LearningStageKnowledgePoint.stage_id == stage.id,
                    LearningStageKnowledgePoint.content_version_id == content_version.id,
                    KnowledgePoint.content_version_id == content_version.id,
                    KnowledgePoint.review_status == "approved",
                )
                .order_by(
                    LearningStageKnowledgePoint.position,
                    KnowledgePoint.source_id,
                )
            )
        )
        stages.append(
            Exam408StageRead(
                source_id=stage.source_id,
                stage_order=stage.stage_order,
                chapter_order=stage.chapter_order,
                chapter=stage.chapter,
                section_title=stage.section_title,
                objective=stage.objective,
                question_count=blueprint.question_count,
                points=[
                    Exam408PointRead(
                        source_id=point.source_id,
                        name=point.name,
                        target_url=exam_408_point_url(
                            point_source_id=point.source_id,
                            course_id=course.id,
                            stage_source_id=stage.source_id,
                        ),
                    )
                    for point in point_rows
                ],
            )
        )
    nonempty_stage_count = sum(bool(stage.points) for stage in stages)
    if nonempty_stage_count != len(stage_source_ids):
        raise Exam408ScopeIncomplete(
            available_stages=nonempty_stage_count,
            required_stages=len(stage_source_ids),
        )
    return Exam408Read(
        course_id=course.id,
        course_title=course.title,
        content_version_id=content_version.id,
        content_version_label=content_version.label,
        access_mode=learning_path_access_mode(content_version, "exam_408"),
        prompt_family=EXAM_408_PROMPT_FAMILY,
        algorithm_version=EXAM_408_ALGORITHM_VERSION,
        stages=stages,
        past_exam_index=_past_exam_index(db, content_version.id, stages),
    )
