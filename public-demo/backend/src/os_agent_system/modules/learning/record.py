from __future__ import annotations

from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    StageBlueprint,
)
from os_agent_system.modules.learning.domain import remaining_retest_opportunities
from os_agent_system.modules.learning.models import (
    LearningSession,
    MasteryState,
    StageAttempt,
    WrongBookEntry,
)
from os_agent_system.modules.learning.schemas import (
    LearningNextTaskRead,
    LearningRecordChapterRead,
    LearningRecordRead,
    LearningRecordStageRead,
    LearningRecordSummaryRead,
    LearningRecordWeakPointRead,
)


def _stage_url(stage_source_id: str, course_id: str) -> str:
    return f"/learn/stages/{stage_source_id}?{urlencode({'courseId': course_id})}"


def _point_url(point_source_id: str, course_id: str, stage_source_id: str) -> str:
    query = urlencode({"courseId": course_id, "stageId": stage_source_id})
    return f"/learn/points/{point_source_id}?{query}"


def _stage_status(
    *,
    attempts: list[StageAttempt],
    blueprint: StageBlueprint,
) -> str:
    if not attempts:
        return "not_started"
    latest = attempts[-1]
    if latest.passed is True:
        return "passed"
    if latest.passed is None:
        return "in_progress"
    if (
        remaining_retest_opportunities(
            retest_opportunities=blueprint.retest_opportunities,
            attempts_used=len(attempts),
            latest_passed=latest.passed,
        )
        > 0
    ):
        return "needs_remediation"
    return "exhausted"


def load_learning_record(
    db: Session,
    *,
    user_id: str,
    course: Course,
    content_version: ContentVersion,
    course_path_binding_id: str | None = None,
    stage_source_ids: tuple[str, ...],
) -> LearningRecordRead:
    stage_rows = list(
        db.execute(
            select(LearningStage, StageBlueprint)
            .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
            .where(
                LearningStage.content_version_id == content_version.id,
                LearningStage.parameter_status == "approved",
                LearningStage.source_id.in_(stage_source_ids),
                StageBlueprint.content_version_id == content_version.id,
                StageBlueprint.parameter_status == "approved",
            )
            .order_by(LearningStage.stage_order, LearningStage.source_id)
        ).tuples()
    )
    scoped_stage_source_ids = [stage.source_id for stage, _ in stage_rows]
    attempts_by_stage: dict[str, list[StageAttempt]] = {
        source_id: [] for source_id in scoped_stage_source_ids
    }
    if scoped_stage_source_ids:
        attempts = list(
            db.scalars(
                select(StageAttempt)
                .join(LearningSession, LearningSession.id == StageAttempt.session_id)
                .where(
                    StageAttempt.user_id == user_id,
                    StageAttempt.content_version_id == content_version.id,
                    StageAttempt.stage_source_id.in_(scoped_stage_source_ids),
                    LearningSession.user_id == user_id,
                    LearningSession.course_id == course.id,
                    LearningSession.content_version_id == content_version.id,
                    StageAttempt.path_type == "beginner",
                    *(
                        (
                            StageAttempt.course_path_binding_id
                            == course_path_binding_id,
                            LearningSession.course_path_binding_id
                            == course_path_binding_id,
                        )
                        if course_path_binding_id is not None
                        else ()
                    ),
                )
                .order_by(
                    StageAttempt.stage_source_id,
                    StageAttempt.attempt_number,
                    StageAttempt.started_at,
                    StageAttempt.id,
                )
            )
        )
        for attempt in attempts:
            attempts_by_stage[attempt.stage_source_id].append(attempt)

    stages: list[LearningRecordStageRead] = []
    latest_attempt_by_stage: dict[str, StageAttempt] = {}
    for stage, blueprint in stage_rows:
        stage_attempts = attempts_by_stage[stage.source_id]
        latest = stage_attempts[-1] if stage_attempts else None
        if latest is not None:
            latest_attempt_by_stage[stage.source_id] = latest
        stages.append(
            LearningRecordStageRead(
                source_id=stage.source_id,
                stage_order=stage.stage_order,
                chapter=stage.chapter,
                objective=stage.objective,
                attempts_used=len(stage_attempts),
                latest_score=latest.score if latest is not None else None,
                latest_passed=latest.passed if latest is not None else None,
                status=_stage_status(
                    attempts=stage_attempts,
                    blueprint=blueprint,
                ),
                completed_at=latest.completed_at if latest is not None else None,
            )
        )

    point_rows = []
    if scoped_stage_source_ids:
        point_rows = list(
            db.execute(
                select(KnowledgePoint, LearningStage)
                .join(
                    LearningStageKnowledgePoint,
                    LearningStageKnowledgePoint.knowledge_point_id
                    == KnowledgePoint.id,
                )
                .join(
                    LearningStage,
                    LearningStage.id == LearningStageKnowledgePoint.stage_id,
                )
                .where(
                    KnowledgePoint.content_version_id == content_version.id,
                    KnowledgePoint.review_status == "approved",
                    LearningStageKnowledgePoint.content_version_id
                    == content_version.id,
                    LearningStage.content_version_id == content_version.id,
                    LearningStage.parameter_status == "approved",
                    LearningStage.source_id.in_(scoped_stage_source_ids),
                )
                .order_by(
                    LearningStage.stage_order,
                    LearningStageKnowledgePoint.position,
                    KnowledgePoint.source_id,
                )
            ).tuples()
        )
    points_by_source: dict[str, KnowledgePoint] = {}
    stage_by_point: dict[str, str] = {}
    for point, stage in point_rows:
        points_by_source.setdefault(point.source_id, point)
        stage_by_point.setdefault(point.source_id, stage.source_id)
    scoped_point_source_ids = set(points_by_source)

    mastery_rows: list[MasteryState] = []
    if scoped_point_source_ids:
        mastery_rows = list(
            db.scalars(
                select(MasteryState)
                .where(
                    MasteryState.user_id == user_id,
                    MasteryState.course_id == course.id,
                    MasteryState.content_version_id == content_version.id,
                    MasteryState.course_path_binding_id == course_path_binding_id,
                    MasteryState.knowledge_point_source_id.in_(
                        scoped_point_source_ids
                    ),
                )
                .order_by(MasteryState.knowledge_point_source_id)
            )
        )
    evidenced_mastery = [row for row in mastery_rows if row.evidence_count > 0]

    open_wrong_question_count = 0
    open_wrong_rows: list[WrongBookEntry] = []
    if scoped_point_source_ids:
        open_wrong_rows = list(
            db.scalars(
                select(WrongBookEntry).where(
                    WrongBookEntry.user_id == user_id,
                    WrongBookEntry.course_id == course.id,
                    WrongBookEntry.content_version_id == content_version.id,
                    WrongBookEntry.course_path_binding_id == course_path_binding_id,
                    WrongBookEntry.status == "open",
                )
            )
        )
        open_wrong_question_count = sum(
            1
            for row in open_wrong_rows
            if scoped_point_source_ids.intersection(row.knowledge_point_source_ids)
        )

    mastery_by_source = {
        row.knowledge_point_source_id: row for row in mastery_rows
    }
    question_difficulties = (
        dict(
            db.execute(
                select(Question.source_id, Question.difficulty).where(
                    Question.content_version_id == content_version.id,
                    Question.source_id.in_(
                        [row.question_source_id for row in open_wrong_rows]
                    ),
                )
            ).tuples().all()
        )
        if open_wrong_rows
        else {}
    )
    weak_wrong_counts: dict[str, int] = {}
    weak_error_counts: dict[str, int] = {}
    weak_difficulties: dict[str, list[str]] = {}
    for wrong_entry in open_wrong_rows:
        for point_source_id in wrong_entry.knowledge_point_source_ids:
            if (
                point_source_id not in points_by_source
                or point_source_id not in stage_by_point
            ):
                continue
            weak_wrong_counts[point_source_id] = (
                weak_wrong_counts.get(point_source_id, 0) + 1
            )
            weak_error_counts[point_source_id] = (
                weak_error_counts.get(point_source_id, 0)
                + wrong_entry.error_count
            )
            difficulty = question_difficulties.get(wrong_entry.question_source_id)
            if difficulty:
                weak_difficulties.setdefault(point_source_id, []).append(
                    difficulty
                )
    weak_points: list[LearningRecordWeakPointRead] = []
    for source_id, wrong_count in weak_wrong_counts.items():
        weak_point = points_by_source[source_id]
        difficulties = weak_difficulties.get(source_id, [])
        difficulty = (
            max(set(difficulties), key=difficulties.count)
            if difficulties
            else weak_point.difficulty
        )
        mastery_state = mastery_by_source.get(source_id)
        weak_points.append(
            LearningRecordWeakPointRead(
                knowledge_point_source_id=source_id,
                knowledge_point_name=weak_point.name,
                chapter=weak_point.chapter,
                difficulty=difficulty,
                open_wrong_question_count=wrong_count,
                total_error_count=weak_error_counts[source_id],
                mastery=(
                    mastery_state.mastery if mastery_state is not None else None
                ),
                target_url=_point_url(
                    source_id,
                    course.id,
                    stage_by_point[source_id],
                ),
                recommendation=(
                    f"先复习“{weak_point.name}”讲解，再回到期末按章刷题验证。"
                ),
            )
        )
    weak_points.sort(
        key=lambda item: (
            -item.total_error_count,
            item.mastery if item.mastery is not None else 1.0,
            item.knowledge_point_source_id,
        )
    )

    tasks: list[LearningNextTaskRead] = []
    in_progress_stages = [
        stage
        for stage in stages
        if stage.status == "in_progress" and stage.source_id in latest_attempt_by_stage
    ]
    if in_progress_stages:
        active_stage = max(
            in_progress_stages,
            key=lambda stage: (
                latest_attempt_by_stage[stage.source_id].started_at,
                latest_attempt_by_stage[stage.source_id].id,
            ),
        )
        tasks.append(
            LearningNextTaskRead(
                kind="resume_stage",
                title=f"继续第 {active_stage.stage_order} 阶段 - {active_stage.chapter}",
                reason="这个阶段已有未完成的正式测试，先从这里接着做。",
                target_url=_stage_url(active_stage.source_id, course.id),
            )
        )

    weak_mastery = sorted(
        (row for row in evidenced_mastery if row.mastery < 0.6),
        key=lambda row: (
            row.mastery,
            -row.evidence_count,
            row.knowledge_point_source_id,
        ),
    )
    for mastery_state in weak_mastery:
        mastery_point = points_by_source[
            mastery_state.knowledge_point_source_id
        ]
        tasks.append(
            LearningNextTaskRead(
                kind="review_weak_point",
                title=f"复习{mastery_point.name}",
                reason="现有正式作答证据显示，这个知识点最需要先补强。",
                target_url=_point_url(
                    mastery_point.source_id,
                    course.id,
                    stage_by_point[mastery_point.source_id],
                ),
            )
        )
        if len(tasks) == 3:
            break

    if not tasks:
        first_not_passed = next(
            (stage for stage in stages if stage.status != "passed"),
            None,
        )
        if first_not_passed is not None:
            if first_not_passed.status == "not_started":
                title = (
                    f"开始第 {first_not_passed.stage_order} 阶段 - "
                    f"{first_not_passed.chapter}"
                )
                reason = "你还没有开始这个阶段，从课程主路线的第一步进入。"
            elif first_not_passed.status == "exhausted":
                title = (
                    f"查看第 {first_not_passed.stage_order} 阶段结果 - "
                    f"{first_not_passed.chapter}"
                )
                reason = "重测机会已用完，只查看结果与后续说明，不提供再次重测。"
            else:
                title = (
                    f"继续第 {first_not_passed.stage_order} 阶段 - "
                    f"{first_not_passed.chapter}"
                )
                reason = "这个阶段尚未通过，先按阶段页给出的补弱步骤继续。"
            tasks.append(
                LearningNextTaskRead(
                    kind="start_stage",
                    title=title,
                    reason=reason,
                    target_url=_stage_url(first_not_passed.source_id, course.id),
                )
            )
        elif evidenced_mastery:
            lowest_mastery = min(
                evidenced_mastery,
                key=lambda item: (
                    item.mastery,
                    -item.evidence_count,
                    item.knowledge_point_source_id,
                ),
            )
            consolidation_point = points_by_source[
                lowest_mastery.knowledge_point_source_id
            ]
            tasks.append(
                LearningNextTaskRead(
                    kind="consolidate_point",
                    title=f"巩固{consolidation_point.name}",
                    reason="课程阶段已经通过，从已有证据中最薄弱的一点开始巩固。",
                    target_url=_point_url(
                        consolidation_point.source_id,
                        course.id,
                        stage_by_point[consolidation_point.source_id],
                    ),
                )
            )
        else:
            tasks.append(
                LearningNextTaskRead(
                    kind="review_route",
                    title="回顾两章学习路线",
                    reason="当前没有新的薄弱证据，返回课程路线做一次整体回顾。",
                    target_url=(
                        f"/learn/beginner?{urlencode({'courseId': course.id})}"
                    ),
                )
            )
    all_attempts = list(
        db.scalars(
            select(StageAttempt)
            .where(
                StageAttempt.user_id == user_id,
                StageAttempt.course_id == course.id,
                StageAttempt.content_version_id == content_version.id,
                *(
                    (StageAttempt.course_path_binding_id == course_path_binding_id,)
                    if course_path_binding_id is not None
                    else ()
                ),
            )
            .order_by(StageAttempt.started_at, StageAttempt.id)
        )
    )
    chapter_by_point = {
        point.source_id: (point.chapter_order, point.chapter)
        for point in points_by_source.values()
    }
    chapter_keys = sorted(
        {(point.chapter_order, point.chapter) for point in points_by_source.values()},
        key=lambda item: (item[0] is None, item[0] or 0, item[1]),
    )
    chapters: list[LearningRecordChapterRead] = []
    for chapter_order, chapter in chapter_keys:
        chapter_point_ids = {
            source_id
            for source_id, key in chapter_by_point.items()
            if key == (chapter_order, chapter)
        }
        chapter_mastery = [
            state
            for state in evidenced_mastery
            if state.knowledge_point_source_id in chapter_point_ids
        ]
        chapter_attempts = [
            attempt
            for attempt in all_attempts
            if (
                attempt.stage_source_id.startswith("FINAL-REVIEW-CHAPTER-")
                and attempt.stage_source_id.endswith(str(chapter_order))
            )
            or attempt.stage_source_id
            in {
                stage.source_id
                for stage, _ in stage_rows
                if (stage.chapter_order, stage.chapter) == (chapter_order, chapter)
            }
        ]
        latest_completed = next(
            (
                attempt
                for attempt in reversed(chapter_attempts)
                if attempt.completed_at is not None
            ),
            None,
        )
        chapters.append(
            LearningRecordChapterRead(
                chapter_order=chapter_order,
                chapter=chapter,
                knowledge_point_count=len(chapter_point_ids),
                evidenced_knowledge_point_count=len(chapter_mastery),
                average_mastery=(
                    round(
                        sum(state.mastery for state in chapter_mastery)
                        / len(chapter_mastery),
                        4,
                    )
                    if chapter_mastery
                    else None
                ),
                attempt_count=len(chapter_attempts),
                latest_score=(
                    latest_completed.score
                    if latest_completed is not None
                    else None
                ),
                weak_point_count=sum(
                    point.chapter == chapter for point in weak_points
                ),
            )
        )

    return LearningRecordRead(
        course_id=course.id,
        course_title=course.title,
        content_version_id=content_version.id,
        content_version_label=content_version.label,
        summary=LearningRecordSummaryRead(
            stage_count=len(stages),
            passed_stage_count=sum(stage.status == "passed" for stage in stages),
            attempt_count=len(all_attempts),
            final_diagnosis_attempt_count=sum(
                attempt.stage_source_id == "FINAL-REVIEW"
                for attempt in all_attempts
            ),
            chapter_practice_attempt_count=sum(
                attempt.stage_source_id.startswith("FINAL-REVIEW-CHAPTER-")
                for attempt in all_attempts
            ),
            evidenced_knowledge_point_count=len(evidenced_mastery),
            open_wrong_question_count=open_wrong_question_count,
        ),
        chapters=chapters,
        stages=stages,
        weak_points=weak_points,
        next_tasks=tasks[:3],
        algorithm_version="learning-record-v3",
    )
