from __future__ import annotations

import hashlib
import json
import re
from typing import Literal
from urllib.parse import urlencode, urlparse

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.access import learning_path_access_mode
from os_agent_system.modules.content.exam_materials import (
    LOCAL_EXAM_COMPARISON_RAW_KEY,
    SUPPLIED_EXAM_RAW_KEY,
    SUPPLIED_EXAM_SOURCE_TYPE,
    local_exam_comparison_errors,
    supplied_exam_errors,
)
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentVersion,
    CoursePathContentBinding,
    KnowledgePoint,
    KnowledgeRelation,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionKnowledgePoint,
    StageBlueprint,
    TeachingContentBlock,
)
from os_agent_system.modules.learning.confusable_content import (
    find_confusable_comparison,
)
from os_agent_system.modules.learning.domain import remaining_retest_opportunities
from os_agent_system.modules.learning.models import (
    LearningPath,
    StageAttempt,
)
from os_agent_system.modules.learning.roadmap import (
    RoadmapPointInput,
    RoadmapRelationInput,
    build_stage_roadmap,
)
from os_agent_system.modules.learning.schemas import (
    ConfusablePointRead,
    CourseReviewQuestionRead,
    KnowledgePointLearningOrderRead,
    KnowledgePointLessonNeighborRead,
    KnowledgePointNavigationRead,
    KnowledgePointNeighborRead,
    KnowledgePointPrerequisiteRead,
    LearningStageOverviewRead,
    PastExamOriginalExplanationRead,
    PastExamQuestionRead,
    PastExamTransferQuestionRead,
    PastExamVerificationSourceRead,
    PracticeReviewExplanationRead,
    PracticeReviewQuestionRead,
    RoadmapEdgeRead,
    RoadmapPointRead,
    RoadmapSegmentRead,
    StageNeighborRead,
    StageRoadmapRead,
    TeachingContentBlockRead,
)

TRUE_EXAM_SOURCE_TYPE = "公开统考真题"
ORIGINAL_PRACTICE_SOURCE_TYPE = "原创练习"
COURSE_MODULE_CODE = r"(?:OV|PT|SC|SD|MM|FS|IO|ST)"
TRUE_EXAM_SOURCE_ID = re.compile(rf"^OS408-{COURSE_MODULE_CODE}-Q-TRUE-(20\d{{2}})-(\d{{2}})$")
ORIGINAL_PRACTICE_SOURCE_ID = re.compile(rf"^OS408-{COURSE_MODULE_CODE}-Q-ORIG-L\d{{2}}-\d{{2}}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
TRUE_EXAM_OPTIONS = {"A", "B", "C", "D"}
TRUE_EXAM_LEGACY_MARKERS = ("王道", "wangdao", "v1.9")


class NavigationLookupError(LookupError):
    code: str

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _student_source_reference(point: KnowledgePoint) -> str:
    source_file = str(point.raw_data.get("来源文件") or "").strip()
    source_position = str(point.raw_data.get("来源位置") or "").strip()
    source_name = source_file.replace("\\", "/").rsplit("/", 1)[-1]
    if "." in source_name:
        source_name = source_name.rsplit(".", 1)[0]
    parts = [part for part in (source_name, source_position) if part]
    return " · ".join(parts) if parts else "已绑定课程资料"


def _json_value(value: object) -> object:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return None
    return value


def _canonical_true_exam_sha256(
    question: Question,
    *,
    year: int,
    number: int,
    options: dict[str, str],
) -> str:
    payload = {
        "year": year,
        "exam_question_number": number,
        "prompt": question.prompt,
        "options": options,
        "standard_answer": question.standard_answer,
    }
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _verified_past_exam_question(question: Question) -> PastExamQuestionRead | None:
    if question.source_type == SUPPLIED_EXAM_SOURCE_TYPE:
        return _supplied_past_exam_question(question)
    raw_data = dict(question.raw_data or {})
    if (
        question.source_type != TRUE_EXAM_SOURCE_TYPE
        or question.review_status != "approved"
        or str(raw_data.get("真题核验状态") or "") != "verified"
        or str(raw_data.get("解析原创声明") or "") != "original"
    ):
        return None

    source_match = TRUE_EXAM_SOURCE_ID.fullmatch(question.source_id)
    year_value = raw_data.get("真题年份")
    number_value = raw_data.get("真题题号")
    if (
        not isinstance(year_value, str | int)
        or isinstance(year_value, bool)
        or not isinstance(number_value, str | int)
        or isinstance(number_value, bool)
    ):
        return None
    try:
        year = int(year_value)
        number = int(number_value)
    except (TypeError, ValueError):
        return None
    if source_match is None or (int(source_match.group(1)), int(source_match.group(2))) != (
        year,
        number,
    ):
        return None

    options_value = _json_value(question.options)
    if not isinstance(options_value, dict) or set(options_value) != TRUE_EXAM_OPTIONS:
        return None
    options = {str(key): str(value).strip() for key, value in options_value.items()}
    if any(not value for value in options.values()) or question.standard_answer not in options:
        return None

    question_sha256 = _canonical_true_exam_sha256(
        question,
        year=year,
        number=number,
        options=options,
    )
    if raw_data.get("真题内容SHA256") != question_sha256 or not SHA256.fullmatch(question_sha256):
        return None

    source_value = _json_value(raw_data.get("核验来源JSON"))
    if not isinstance(source_value, list) or len(source_value) < 2:
        return None
    verification_sources: list[PastExamVerificationSourceRead] = []
    hosts: set[str] = set()
    for source in source_value:
        if not isinstance(source, dict):
            return None
        publisher = str(source.get("publisher") or "").strip()
        url = str(source.get("url") or "").strip()
        accessed_at = str(source.get("accessed_at") or "").strip()
        content_sha256 = str(source.get("content_sha256") or "").strip()
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        source_text = json.dumps(source, ensure_ascii=False).lower()
        if (
            not publisher
            or parsed.scheme != "https"
            or not host
            or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", accessed_at)
            or content_sha256 != question_sha256
            or any(marker.lower() in source_text for marker in TRUE_EXAM_LEGACY_MARKERS)
        ):
            return None
        hosts.add(host)
        verification_sources.append(
            PastExamVerificationSourceRead(
                publisher=publisher,
                url=url,
                accessed_at=accessed_at,
                content_sha256=content_sha256,
            )
        )
    if len(hosts) != len(verification_sources):
        return None

    explanation_value = _json_value(raw_data.get("原创解析JSON"))
    if not isinstance(explanation_value, dict):
        return None
    option_analysis_value = _json_value(explanation_value.get("option_analysis"))
    if (
        not isinstance(option_analysis_value, dict)
        or set(option_analysis_value) != TRUE_EXAM_OPTIONS
    ):
        return None
    answer_logic = str(explanation_value.get("answer_logic") or "").strip()
    decision_rule = str(explanation_value.get("decision_rule") or "").strip()
    option_analysis = {str(key): str(value).strip() for key, value in option_analysis_value.items()}
    if not answer_logic or not decision_rule or any(not item for item in option_analysis.values()):
        return None

    transfer_value = _json_value(raw_data.get("原创迁移题JSON"))
    if not isinstance(transfer_value, dict):
        return None
    transfer_options_value = _json_value(transfer_value.get("options"))
    if (
        not isinstance(transfer_options_value, dict)
        or set(transfer_options_value) != TRUE_EXAM_OPTIONS
    ):
        return None
    transfer_options = {
        str(key): str(value).strip() for key, value in transfer_options_value.items()
    }
    transfer_prompt = str(transfer_value.get("prompt") or "").strip()
    transfer_answer = str(transfer_value.get("standard_answer") or "").strip()
    transfer_explanation = str(transfer_value.get("explanation") or "").strip()
    if (
        not transfer_prompt
        or transfer_answer not in transfer_options
        or not transfer_explanation
        or any(not item for item in transfer_options.values())
    ):
        return None

    tags_value = _json_value(raw_data.get("能力标签JSON"))
    if not isinstance(tags_value, list):
        return None
    capability_tags = [str(tag).strip() for tag in tags_value if str(tag).strip()]
    if not capability_tags:
        return None

    original_payload = json.dumps(
        {"explanation": explanation_value, "transfer": transfer_value},
        ensure_ascii=False,
    ).lower()
    if any(marker.lower() in original_payload for marker in TRUE_EXAM_LEGACY_MARKERS):
        return None
    local_comparison = _json_value(raw_data.get(LOCAL_EXAM_COMPARISON_RAW_KEY))
    if raw_data.get(LOCAL_EXAM_COMPARISON_RAW_KEY) not in (
        None,
        "",
    ) and local_exam_comparison_errors(
        local_comparison, source_id=question.source_id, question_sha256=question_sha256
    ):
        return None
    return PastExamQuestionRead(
        source_id=question.source_id,
        year=year,
        exam_question_number=number,
        prompt=question.prompt,
        options=options,
        standard_answer=str(question.standard_answer),
        capability_tags=capability_tags,
        question_sha256=question_sha256,
        verification_sources=verification_sources,
        material_sources=local_comparison["source_documents"]
        if isinstance(local_comparison, dict)
        else [],
        version_note=local_comparison["version_note"]
        if isinstance(local_comparison, dict)
        else None,
        original_explanation=PastExamOriginalExplanationRead(
            answer_logic=answer_logic,
            decision_rule=decision_rule,
            option_analysis=option_analysis,
        ),
        original_transfer_question=PastExamTransferQuestionRead(
            prompt=transfer_prompt,
            options=transfer_options,
            standard_answer=transfer_answer,
            explanation=transfer_explanation,
        ),
    )


def _supplied_past_exam_question(question: Question) -> PastExamQuestionRead | None:
    raw_data = dict(question.raw_data or {})
    if (
        question.review_status != "approved"
        or question.answer_status not in {"verified", "needs_review"}
        or raw_data.get("解析原创声明") != "original"
    ):
        return None
    metadata = _json_value(raw_data.get(SUPPLIED_EXAM_RAW_KEY))
    options = _json_value(question.options)
    if supplied_exam_errors(
        source_id=question.source_id,
        prompt=question.prompt,
        options=options,
        standard_answer=question.standard_answer,
        metadata=metadata,
    ):
        return None
    assert isinstance(metadata, dict)
    if question.answer_status != (
        "needs_review" if metadata.get("answer_verification_status") == "disputed" else "verified"
    ):
        return None
    try:
        return PastExamQuestionRead(
            source_id=question.source_id,
            year=metadata["year"],
            exam_question_number=metadata["number"],
            question_type=metadata["question_type"],
            answer_verification_status=metadata.get("answer_verification_status", "verified"),
            answer_candidates=metadata.get("answer_candidates", []),
            prompt=question.prompt,
            options=options,
            standard_answer=question.standard_answer or "",
            capability_tags=metadata["capability_tags"],
            question_sha256=metadata["record_sha256"],
            provenance_kind="supplied_documents",
            material_sources=metadata["source_documents"],
            prompt_blocks=metadata["prompt_blocks"],
            subquestions=metadata["subquestions"],
            version_note=metadata.get("version_note"),
            review_positions=metadata.get("review_positions", []),
            original_explanation=metadata["original_explanation"],
            original_transfer_question=metadata.get("original_transfer_question"),
        )
    except ValidationError:
        # A malformed record cannot make the entire authorized lesson/index fail.
        return None


def _review_practice_question(question: Question) -> PracticeReviewQuestionRead | None:
    raw_data = dict(question.raw_data or {})
    if (
        question.source_type != ORIGINAL_PRACTICE_SOURCE_TYPE
        or question.review_status != "approved"
        or ORIGINAL_PRACTICE_SOURCE_ID.fullmatch(question.source_id) is None
        or str(raw_data.get("解析原创声明") or "") != "original"
    ):
        return None
    options_value = _json_value(question.options)
    if not isinstance(options_value, dict) or set(options_value) != TRUE_EXAM_OPTIONS:
        return None
    options = {str(key): str(value).strip() for key, value in options_value.items()}
    if any(not value for value in options.values()) or question.standard_answer not in options:
        return None

    explanation_value = _json_value(raw_data.get("原创解析JSON"))
    if not isinstance(explanation_value, dict):
        return None
    answer_logic = str(explanation_value.get("answer_logic") or "").strip()
    option_analysis_value = _json_value(explanation_value.get("option_analysis"))
    if (
        not answer_logic
        or not isinstance(option_analysis_value, dict)
        or set(option_analysis_value) != TRUE_EXAM_OPTIONS
    ):
        return None
    option_analysis = {str(key): str(value).strip() for key, value in option_analysis_value.items()}
    if any(not value for value in option_analysis.values()):
        return None
    tags_value = _json_value(raw_data.get("能力标签JSON"))
    if not isinstance(tags_value, list):
        return None
    misconception_tags = [str(tag).strip() for tag in tags_value if str(tag).strip()]
    if not misconception_tags:
        return None
    original_text = json.dumps(explanation_value, ensure_ascii=False).lower()
    if any(marker.lower() in original_text for marker in TRUE_EXAM_LEGACY_MARKERS):
        return None
    return PracticeReviewQuestionRead(
        source_id=question.source_id,
        difficulty=str(question.difficulty or "未分级"),
        prompt=question.prompt,
        options=options,
        standard_answer=str(question.standard_answer),
        misconception_tags=misconception_tags,
        original_explanation=PracticeReviewExplanationRead(
            answer_logic=answer_logic,
            option_analysis=option_analysis,
        ),
    )


def _approved_stage_rows(
    db: Session,
    content_version_id: str,
    stage_source_ids: tuple[str, ...] | None = None,
) -> list[tuple[LearningStage, StageBlueprint]]:
    query = (
        select(LearningStage, StageBlueprint)
        .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
        .where(
            LearningStage.content_version_id == content_version_id,
            LearningStage.parameter_status == "approved",
            StageBlueprint.content_version_id == content_version_id,
            StageBlueprint.parameter_status == "approved",
        )
        .order_by(LearningStage.stage_order, LearningStage.source_id)
    )
    if stage_source_ids is not None:
        query = query.where(LearningStage.source_id.in_(stage_source_ids))
    return list(db.execute(query).tuples())


def validate_position_target(
    db: Session,
    *,
    content_version_id: str,
    stage_source_id: str,
    point_source_id: str,
    stage_source_ids: tuple[str, ...] | None = None,
) -> tuple[str, ...]:
    stage_rows = _approved_stage_rows(
        db,
        content_version_id,
        stage_source_ids,
    )
    stage = next(
        (candidate for candidate, _ in stage_rows if candidate.source_id == stage_source_id),
        None,
    )
    if stage is None:
        raise NavigationLookupError("stage_not_found")

    point_id = db.scalar(
        select(KnowledgePoint.id)
        .join(
            LearningStageKnowledgePoint,
            LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
        )
        .where(
            LearningStageKnowledgePoint.content_version_id == content_version_id,
            LearningStageKnowledgePoint.stage_id == stage.id,
            KnowledgePoint.content_version_id == content_version_id,
            KnowledgePoint.source_id == point_source_id,
            KnowledgePoint.review_status == "approved",
        )
    )
    if point_id is None:
        raise NavigationLookupError("point_not_in_stage")

    return tuple(candidate.source_id for candidate, _ in stage_rows)


def load_stage_roadmap(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
    course_path_binding_id: str | None = None,
    stage_source_id: str,
    stage_source_ids: tuple[str, ...] | None = None,
    path_type: str = "beginner",
) -> StageRoadmapRead:
    if course_path_binding_id is None:
        course_path_binding_id = db.scalar(
            select(CoursePathContentBinding.id)
            .where(
                CoursePathContentBinding.course_id == course_id,
                CoursePathContentBinding.content_version_id == content_version_id,
                CoursePathContentBinding.path_type
                == ("course_current" if path_type != "exam_408" else "exam_408"),
                CoursePathContentBinding.status.in_(("active", "draft")),
            )
            .limit(1)
        )
    if course_path_binding_id is None:
        raise NavigationLookupError("content_generation_not_found")
    stage_rows = _approved_stage_rows(
        db,
        content_version_id,
        stage_source_ids,
    )
    matching_row = next(
        (
            (stage, blueprint)
            for stage, blueprint in stage_rows
            if stage.source_id == stage_source_id
        ),
        None,
    )
    if matching_row is None:
        raise NavigationLookupError("stage_not_found")
    stage, blueprint = matching_row

    point_rows = list(
        db.execute(
            select(KnowledgePoint, LearningStageKnowledgePoint.position)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
            )
            .where(
                LearningStageKnowledgePoint.content_version_id == content_version_id,
                LearningStageKnowledgePoint.stage_id == stage.id,
                KnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.review_status == "approved",
            )
            .order_by(
                LearningStageKnowledgePoint.position,
                KnowledgePoint.source_id,
            )
        ).tuples()
    )
    point_source_by_database_id = {point.id: point.source_id for point, _ in point_rows}
    relation_rows = list(
        db.scalars(
            select(KnowledgeRelation)
            .where(
                KnowledgeRelation.content_version_id == content_version_id,
                KnowledgeRelation.review_status == "approved",
            )
            .order_by(KnowledgeRelation.source_id)
        )
    )
    roadmap = build_stage_roadmap(
        [
            RoadmapPointInput(
                source_id=point.source_id,
                name=point.name,
                chapter=point.chapter,
                learning_unit=point.learning_unit,
                node_type=point.node_type,
                position=position,
            )
            for point, position in point_rows
        ],
        [
            RoadmapRelationInput(
                source_id=relation.source_id,
                from_source_id=point_source_by_database_id[relation.from_knowledge_point_id],
                to_source_id=point_source_by_database_id[relation.to_knowledge_point_id],
                relation_type=relation.relation_type,
            )
            for relation in relation_rows
            if relation.from_knowledge_point_id in point_source_by_database_id
            and relation.to_knowledge_point_id in point_source_by_database_id
        ],
    )

    learning_path = db.scalar(
        select(LearningPath).where(
            LearningPath.user_id == user_id,
            LearningPath.course_id == course_id,
            LearningPath.content_version_id == content_version_id,
            LearningPath.course_path_binding_id == course_path_binding_id,
            LearningPath.path_type == path_type,
            LearningPath.status == "active",
        )
    )
    current_point_source_id = (
        learning_path.current_knowledge_point_source_id
        if learning_path is not None and learning_path.current_stage_source_id == stage_source_id
        else None
    )
    attempts = list(
        db.scalars(
            select(StageAttempt)
            .where(
                StageAttempt.user_id == user_id,
                StageAttempt.course_id == course_id,
                StageAttempt.content_version_id == content_version_id,
                StageAttempt.course_path_binding_id == course_path_binding_id,
                StageAttempt.stage_source_id == stage_source_id,
                StageAttempt.path_type == path_type,
            )
            .order_by(StageAttempt.attempt_number, StageAttempt.id)
        )
    )
    attempt_count = len(attempts)
    latest_passed = attempts[-1].passed if attempts else None
    stage_read = LearningStageOverviewRead(
        source_id=stage.source_id,
        stage_order=stage.stage_order,
        chapter_order=stage.chapter_order,
        chapter=stage.chapter,
        difficulty_level=stage.difficulty_level,
        objective=stage.objective,
        question_count=blueprint.question_count,
        retest_opportunities=blueprint.retest_opportunities,
        attempts_used=attempt_count,
        latest_passed=latest_passed,
        retests_remaining=remaining_retest_opportunities(
            retest_opportunities=blueprint.retest_opportunities,
            attempts_used=attempt_count,
            latest_passed=latest_passed,
        ),
    )
    route_position_by_source_id = {
        source_id: index for index, source_id in enumerate(roadmap.ordered_source_ids, start=1)
    }

    stage_index = next(
        index for index, (candidate, _) in enumerate(stage_rows) if candidate.id == stage.id
    )

    def neighbor(index: int) -> StageNeighborRead | None:
        if index < 0 or index >= len(stage_rows):
            return None
        candidate, _ = stage_rows[index]
        return StageNeighborRead(
            source_id=candidate.source_id,
            chapter=candidate.chapter,
            objective=candidate.objective,
        )

    return StageRoadmapRead(
        course_id=course_id,
        content_version_id=content_version_id,
        course_path_binding_id=course_path_binding_id,
        stage=stage_read,
        algorithm_version=roadmap.algorithm_version,
        ordered_source_ids=list(roadmap.ordered_source_ids),
        segments=[
            RoadmapSegmentRead(
                key=segment.key,
                title=segment.title,
                points=[
                    RoadmapPointRead(
                        source_id=point.source_id,
                        name=point.name,
                        learning_unit=point.learning_unit,
                        position=route_position_by_source_id[point.source_id],
                        learning_state=(
                            "current"
                            if point.source_id == current_point_source_id
                            else "not_started"
                        ),
                    )
                    for point in segment.points
                ],
            )
            for segment in roadmap.segments
        ],
        edges=[
            RoadmapEdgeRead(
                source_id=edge.source_id,
                from_source_id=edge.from_source_id,
                to_source_id=edge.to_source_id,
                kind=edge.kind,
            )
            for edge in roadmap.edges
        ],
        previous_stage=neighbor(stage_index - 1),
        next_stage=neighbor(stage_index + 1),
    )


def load_knowledge_point_navigation(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
    course_path_binding_id: str | None = None,
    stage_source_id: str,
    point_source_id: str,
    stage_source_ids: tuple[str, ...] | None = None,
    include_exam_extension: bool = False,
    path_type: str = "beginner",
    access_mode_override: Literal["public", "teacher_review_online", "review_qa"] | None = None,
) -> KnowledgePointNavigationRead:
    roadmap = load_stage_roadmap(
        db,
        user_id=user_id,
        course_id=course_id,
        content_version_id=content_version_id,
        course_path_binding_id=course_path_binding_id,
        stage_source_id=stage_source_id,
        stage_source_ids=stage_source_ids,
        path_type=path_type,
    )
    point_by_id = {
        point.source_id: point for segment in roadmap.segments for point in segment.points
    }
    point = point_by_id.get(point_source_id)
    if point is None:
        raise NavigationLookupError("point_not_in_stage")
    point_index = roadmap.ordered_source_ids.index(point_source_id)

    point_record = db.scalar(
        select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == content_version_id,
            KnowledgePoint.source_id == point_source_id,
            KnowledgePoint.review_status == "approved",
        )
    )
    if point_record is None:
        raise NavigationLookupError("point_not_in_stage")
    layered_content = db.scalar(
        select(LayeredContent)
        .where(
            LayeredContent.content_version_id == content_version_id,
            LayeredContent.knowledge_point_id == point_record.id,
            LayeredContent.review_status == "approved",
        )
        .order_by(LayeredContent.source_id)
        .limit(1)
    )
    content_version_record = db.get(ContentVersion, content_version_id)
    if content_version_record is None:
        raise NavigationLookupError("content_version_not_found")
    content_version_label = content_version_record.label
    workbook_sha256 = content_version_record.workbook_sha256
    access_mode = access_mode_override or learning_path_access_mode(
        content_version_record, path_type
    )

    confusable_relations = list(
        db.scalars(
            select(KnowledgeRelation)
            .where(
                KnowledgeRelation.content_version_id == content_version_id,
                KnowledgeRelation.relation_type == "易混淆",
                KnowledgeRelation.review_status == "approved",
                or_(
                    KnowledgeRelation.from_knowledge_point_id == point_record.id,
                    KnowledgeRelation.to_knowledge_point_id == point_record.id,
                ),
            )
            .order_by(KnowledgeRelation.source_id)
        )
    )
    counterpart_ids = {
        (
            relation.to_knowledge_point_id
            if relation.from_knowledge_point_id == point_record.id
            else relation.from_knowledge_point_id
        )
        for relation in confusable_relations
    }
    counterpart_query = select(KnowledgePoint).where(
        KnowledgePoint.id.in_(counterpart_ids),
        KnowledgePoint.content_version_id == content_version_id,
        KnowledgePoint.review_status == "approved",
    )
    if stage_source_ids is not None:
        authorized_counterpart_ids = (
            select(LearningStageKnowledgePoint.knowledge_point_id)
            .join(
                LearningStage,
                LearningStage.id == LearningStageKnowledgePoint.stage_id,
            )
            .where(
                LearningStageKnowledgePoint.content_version_id == content_version_id,
                LearningStage.content_version_id == content_version_id,
                LearningStage.source_id.in_(stage_source_ids),
                LearningStage.parameter_status == "approved",
            )
            .distinct()
        )
        counterpart_query = counterpart_query.where(
            KnowledgePoint.id.in_(authorized_counterpart_ids)
        )
    counterpart_by_id = {
        counterpart.id: counterpart for counterpart in db.scalars(counterpart_query)
    }
    confusable_points = []
    for relation in confusable_relations:
        counterpart_id = (
            relation.to_knowledge_point_id
            if relation.from_knowledge_point_id == point_record.id
            else relation.from_knowledge_point_id
        )
        counterpart = counterpart_by_id.get(counterpart_id)
        if counterpart is None:
            continue
        relation_from_source_id = (
            point_record.source_id
            if relation.from_knowledge_point_id == point_record.id
            else counterpart.source_id
        )
        relation_to_source_id = (
            counterpart.source_id
            if relation.from_knowledge_point_id == point_record.id
            else point_record.source_id
        )
        matched_comparison = find_confusable_comparison(
            workbook_sha256=workbook_sha256,
            relation_source_id=relation.source_id,
            from_source_id=relation_from_source_id,
            to_source_id=relation_to_source_id,
        )
        if matched_comparison is None:
            continue
        comparison_version, comparison = matched_comparison
        current_is_from = relation.from_knowledge_point_id == point_record.id
        confusable_points.append(
            ConfusablePointRead(
                source_id=counterpart.source_id,
                relation_source_id=relation.source_id,
                name=counterpart.name,
                core_difference=comparison.core_difference,
                current_point_explanation=(
                    comparison.from_explanation if current_is_from else comparison.to_explanation
                ),
                counterpart_explanation=(
                    comparison.to_explanation if current_is_from else comparison.from_explanation
                ),
                judgment_tip=comparison.judgment_tip,
                source_reference=comparison.source_reference,
                comparison_version=comparison_version,
            )
        )

    def neighbor(index: int) -> KnowledgePointNeighborRead | None:
        if index < 0 or index >= len(roadmap.ordered_source_ids):
            return None
        neighbor_point = point_by_id[roadmap.ordered_source_ids[index]]
        return KnowledgePointNeighborRead(
            source_id=neighbor_point.source_id,
            name=neighbor_point.name,
        )

    def lesson_neighbor(
        stage_source_id: str | None,
        *,
        last: bool,
    ) -> KnowledgePointLessonNeighborRead | None:
        if stage_source_id is None:
            return None
        order = (
            LearningStageKnowledgePoint.position.desc()
            if last
            else LearningStageKnowledgePoint.position.asc()
        )
        row = db.execute(
            select(KnowledgePoint.source_id, KnowledgePoint.name)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
            )
            .join(
                LearningStage,
                LearningStage.id == LearningStageKnowledgePoint.stage_id,
            )
            .where(
                LearningStage.content_version_id == content_version_id,
                LearningStage.source_id == stage_source_id,
                LearningStage.parameter_status == "approved",
                LearningStageKnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.content_version_id == content_version_id,
                KnowledgePoint.review_status == "approved",
            )
            .order_by(order, KnowledgePoint.source_id)
            .limit(1)
        ).one_or_none()
        if row is None:
            return None
        return KnowledgePointLessonNeighborRead(
            stage_source_id=stage_source_id,
            point_source_id=row[0],
            name=row[1],
        )

    recommended_edge = next(
        (
            edge
            for edge in roadmap.edges
            if edge.kind == "recommended" and edge.to_source_id == point_source_id
        ),
        None,
    )
    recommended_predecessor = None
    if recommended_edge is not None:
        predecessor = point_by_id[recommended_edge.from_source_id]
        recommended_predecessor = KnowledgePointNeighborRead(
            source_id=predecessor.source_id,
            name=predecessor.name,
        )
    required_predecessor_source_ids = {
        edge.from_source_id
        for edge in roadmap.edges
        if edge.kind == "formal" and edge.to_source_id == point_source_id
    }
    required_predecessors = [
        KnowledgePointNeighborRead(
            source_id=predecessor_source_id,
            name=point_by_id[predecessor_source_id].name,
        )
        for predecessor_source_id in roadmap.ordered_source_ids
        if predecessor_source_id in required_predecessor_source_ids
    ]

    prerequisite_rows = list(db.execute(select(KnowledgePoint, LearningStage.source_id).join(
        KnowledgeRelation, KnowledgeRelation.from_knowledge_point_id == KnowledgePoint.id,
    ).join(LearningStageKnowledgePoint,
        LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
    ).join(LearningStage, LearningStage.id == LearningStageKnowledgePoint.stage_id).where(
        KnowledgeRelation.to_knowledge_point_id == point_record.id,
        KnowledgeRelation.content_version_id == content_version_id,
        KnowledgeRelation.review_status == "approved",
        KnowledgeRelation.relation_type.in_(("前置于", "学习先于", "formal")),
        KnowledgePoint.content_version_id == content_version_id,
        KnowledgePoint.review_status == "approved",
        LearningStage.content_version_id == content_version_id,
        LearningStage.parameter_status == "approved",
        LearningStage.source_id.in_(stage_source_ids or (stage_source_id,)),
    ).order_by(LearningStage.stage_order, LearningStageKnowledgePoint.position)).tuples())
    prerequisite_explanations: dict[str, str] = {}
    if prerequisite_rows:
        definitions = db.scalars(select(TeachingContentBlock).where(
            TeachingContentBlock.content_version_id == content_version_id,
            TeachingContentBlock.knowledge_point_id.in_([item.id for item, _ in prerequisite_rows]),
            TeachingContentBlock.review_status == "approved",
            TeachingContentBlock.block_type.in_(("definition", "paragraph")),
        ).order_by(TeachingContentBlock.block_type, TeachingContentBlock.block_order))
        for definition in definitions:
            if definition.text:
                brief = definition.text.split("。")[0]
                if len(brief) <= 320:
                    prerequisite_explanations.setdefault(
                        definition.knowledge_point_id, brief + "。"
                    )
    prerequisites_by_id: dict[str, KnowledgePointPrerequisiteRead] = {}
    for prerequisite, prerequisite_stage in prerequisite_rows:
        prerequisites_by_id.setdefault(prerequisite.source_id, KnowledgePointPrerequisiteRead(
            source_id=prerequisite.source_id, name=prerequisite.name,
            stage_source_id=prerequisite_stage,
            explanation=prerequisite_explanations.get(prerequisite.id),
        ))
    teaching_blocks: list[TeachingContentBlockRead] = []
    past_exam_questions: list[PastExamQuestionRead] = []
    review_practice_questions: list[PracticeReviewQuestionRead] = []
    block_rows = list(
        db.scalars(
            select(TeachingContentBlock)
            .where(
                TeachingContentBlock.content_version_id == content_version_id,
                TeachingContentBlock.knowledge_point_id == point_record.id,
                TeachingContentBlock.review_status == "approved",
            )
            .order_by(
                TeachingContentBlock.block_order,
                TeachingContentBlock.source_id,
            )
        )
    )
    asset_source_ids = {
        block.asset_source_id for block in block_rows if block.asset_source_id is not None
    }
    approved_asset_ids = set(
        db.scalars(
            select(ContentAsset.source_id).where(
                ContentAsset.content_version_id == content_version_id,
                ContentAsset.source_id.in_(asset_source_ids),
                ContentAsset.asset_scope == "knowledge_point",
                ContentAsset.knowledge_point_source_id == point_source_id,
                ContentAsset.review_status == "approved",
            )
        )
    )
    for block in block_rows:
        asset_url = None
        if block.block_type == "image" and block.asset_source_id in approved_asset_ids:
            asset_url = (
                f"/api/v1/learning/knowledge-points/{point_source_id}/assets/"
                f"{block.asset_source_id}?"
                + urlencode(
                    {
                        "course_id": course_id,
                        "stage_source_id": stage_source_id,
                        "path_type": path_type,
                        "content_version_id": content_version_id,
                    }
                )
            )
        teaching_blocks.append(
            TeachingContentBlockRead(
                source_id=block.source_id,
                block_order=block.block_order,
                block_type=block.block_type,
                title=block.title,
                text=block.text,
                payload=block.payload,
                asset_source_id=block.asset_source_id,
                asset_url=asset_url,
                source_reference=block.source_reference,
            )
        )

    if include_exam_extension:
        true_exam_rows = list(
            db.scalars(
                select(Question)
                .join(
                    QuestionKnowledgePoint,
                    QuestionKnowledgePoint.question_id == Question.id,
                )
                .where(
                    Question.content_version_id == content_version_id,
                    QuestionKnowledgePoint.knowledge_point_id == point_record.id,
                    Question.source_type.in_({TRUE_EXAM_SOURCE_TYPE, SUPPLIED_EXAM_SOURCE_TYPE}),
                    Question.review_status == "approved",
                )
                .order_by(Question.source_id)
            )
        )
        past_exam_questions = [
            verified
            for question in true_exam_rows
            if (verified := _verified_past_exam_question(question)) is not None
        ]
        figure_ids = {
            block.asset_source_id
            for question in past_exam_questions
            for block in question.prompt_blocks
            if block.kind == "image"
        }
        figure_hashes = dict(
            db.execute(
                select(ContentAsset.source_id, ContentAsset.hash_manifest).where(
                    ContentAsset.content_version_id == content_version_id,
                    ContentAsset.source_id.in_(figure_ids),
                    ContentAsset.asset_scope == "knowledge_point",
                    ContentAsset.knowledge_point_source_id == point_source_id,
                    ContentAsset.review_status == "approved",
                )
            )
            .tuples()
            .all()
        )
        checked_questions = []
        for exam_question in past_exam_questions:
            figures_valid = True
            for figure in exam_question.prompt_blocks:
                if figure.kind != "image":
                    continue
                if (
                    figure.asset_source_id is None
                    or figure_hashes.get(figure.asset_source_id) != figure.asset_sha256
                ):
                    figures_valid = False
                    break
                figure.asset_url = (
                    f"/api/v1/learning/knowledge-points/{point_source_id}/assets/"
                    f"{figure.asset_source_id}?"
                    + urlencode(
                        {
                            "course_id": course_id,
                            "content_version_id": content_version_id,
                            "stage_source_id": stage_source_id,
                            "path_type": path_type,
                        }
                    )
                )
            if figures_valid:
                checked_questions.append(exam_question)
        past_exam_questions = checked_questions
        past_exam_questions.sort(
            key=lambda question: (
                question.year,
                question.exam_question_number,
                question.source_id,
            )
        )
        if access_mode in {"teacher_review_online", "review_qa"}:
            practice_rows = list(
                db.scalars(
                    select(Question)
                    .join(
                        QuestionKnowledgePoint,
                        QuestionKnowledgePoint.question_id == Question.id,
                    )
                    .where(
                        Question.content_version_id == content_version_id,
                        QuestionKnowledgePoint.knowledge_point_id == point_record.id,
                        Question.source_type == ORIGINAL_PRACTICE_SOURCE_TYPE,
                        Question.review_status == "approved",
                    )
                    .order_by(Question.source_id)
                )
            )
            review_practice_questions = [
                review_question
                for question in practice_rows
                if (review_question := _review_practice_question(question)) is not None
            ]

    course_review_questions: list[CourseReviewQuestionRead] = []
    if access_mode == "teacher_review_online" and path_type != "exam_408":
        for question in db.scalars(
            select(Question)
            .join(QuestionKnowledgePoint, QuestionKnowledgePoint.question_id == Question.id)
            .where(
                Question.content_version_id == content_version_id,
                QuestionKnowledgePoint.knowledge_point_id == point_record.id,
                Question.source_type.in_(("原创初学者练习", "本校期末真题")),
                Question.review_status == "approved",
            )
            .order_by(Question.source_id)
        ):
            raw_options = question.options
            options = (
                {str(key): str(value) for key, value in raw_options.items()}
                if isinstance(raw_options, dict)
                else {str(index + 1): str(value) for index, value in enumerate(raw_options)}
                if isinstance(raw_options, list)
                else {}
            )
            course_review_questions.append(
                CourseReviewQuestionRead(
                    source_id=question.source_id,
                    source_type=question.source_type,
                    question_type=question.question_type,
                    prompt=question.prompt,
                    options=options,
                    option_text=raw_options if isinstance(raw_options, str) else None,
                    standard_answer=question.standard_answer,
                    explanation=question.explanation,
                )
            )

    return KnowledgePointNavigationRead(
        course_path_binding_id=course_path_binding_id,
        course_id=course_id,
        content_version_id=content_version_id,
        content_version_label=content_version_label,
        access_mode=access_mode,
        stage_source_id=stage_source_id,
        source_id=point.source_id,
        name=point.name,
        aliases=point_record.aliases,
        chapter=roadmap.stage.chapter,
        learning_unit=point.learning_unit,
        position=point.position,
        source_reference=_student_source_reference(point_record),
        learning_objective=point_record.learning_objective,
        mastery_requirement=point_record.mastery_requirement,
        teaching_scope=point_record.teaching_scope,
        beginner_explanation=(
            layered_content.beginner_explanation if layered_content is not None else None
        ),
        reinforcement_explanation=(
            layered_content.reinforcement_explanation if layered_content is not None else None
        ),
        exam_extension=(
            layered_content.exam_extension
            if include_exam_extension and layered_content is not None
            else None
        ),
        teaching_blocks=teaching_blocks,
        prerequisites=list(prerequisites_by_id.values()),
        past_exam_questions=past_exam_questions,
        review_practice_questions=review_practice_questions,
        review_course_questions=course_review_questions,
        learning_order=KnowledgePointLearningOrderRead(
            required_predecessors=required_predecessors,
            recommended_predecessor=recommended_predecessor,
        ),
        confusable_points=confusable_points,
        previous_point=neighbor(point_index - 1),
        next_point=neighbor(point_index + 1),
        previous_lesson=lesson_neighbor(
            roadmap.previous_stage.source_id if roadmap.previous_stage else None,
            last=True,
        ),
        next_lesson=lesson_neighbor(
            roadmap.next_stage.source_id if roadmap.next_stage else None,
            last=False,
        ),
    )
