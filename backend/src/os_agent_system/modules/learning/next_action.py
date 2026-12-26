from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, load_only

from os_agent_system.modules.content.models import (
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    TeachingContentBlock,
)
from os_agent_system.modules.learning.checkpoints import CheckpointFact, load_checkpoint_facts
from os_agent_system.modules.learning.exam_training_models import (
    ExamPracticeAttempt,
    ExamPracticeDraftRevision,
    ExamPracticeSubmission,
)
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
)
from os_agent_system.modules.learning.models import ReviewSchedule, StageAttempt
from os_agent_system.modules.learning.schemas import (
    LearningContinueTargetRead,
    LearningNextActionRead,
    LessonPracticeEvidenceRead,
)


@dataclass
class LessonNextPreload:
    points: list[tuple[KnowledgePoint, str]]
    practice_facts: list[CheckpointFact]
    attempts: list[StageAttempt]
    reviews: list[ReviewSchedule]
    delayed_blocks: list[TeachingContentBlock]
    exam_drafts: list[ExamPracticeAttempt]


def load_lesson_next_preload(
    db: Session,
    user_id: str,
    version_ids: list[str],
    course_ids: list[str],
    binding_ids: list[str],
) -> LessonNextPreload:
    rows = list(
        db.execute(
            select(KnowledgePoint, LearningStage.source_id)
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.knowledge_point_id == KnowledgePoint.id,
            )
            .join(LearningStage, LearningStage.id == LearningStageKnowledgePoint.stage_id)
            .where(
                KnowledgePoint.content_version_id.in_(version_ids),
                KnowledgePoint.review_status == "approved",
                LearningStage.content_version_id == KnowledgePoint.content_version_id,
                LearningStageKnowledgePoint.content_version_id == KnowledgePoint.content_version_id,
                LearningStage.parameter_status == "approved",
            )
            .order_by(LearningStage.stage_order, LearningStageKnowledgePoint.position)
        ).tuples()
    )
    facts = load_checkpoint_facts(db, user_id, course_ids, version_ids, binding_ids)
    ranked_attempts = (
        select(
            StageAttempt.id.label("id"),
            func.row_number()
            .over(
                partition_by=(
                    StageAttempt.course_id,
                    StageAttempt.content_version_id,
                    StageAttempt.course_path_binding_id,
                    StageAttempt.stage_source_id,
                    StageAttempt.path_type,
                ),
                order_by=(StageAttempt.attempt_number.desc(), StageAttempt.started_at.desc()),
            )
            .label("row_rank"),
        )
        .where(
            StageAttempt.user_id == user_id,
            StageAttempt.course_id.in_(course_ids),
            StageAttempt.content_version_id.in_(version_ids),
            StageAttempt.course_path_binding_id.in_(binding_ids),
        )
        .subquery()
    )
    attempts = list(
        db.scalars(
            select(StageAttempt)
            .join(ranked_attempts, ranked_attempts.c.id == StageAttempt.id)
            .where(ranked_attempts.c.row_rank == 1)
            .order_by(StageAttempt.started_at.desc())
        )
    )
    reviews = list(
        db.scalars(
            select(ReviewSchedule)
            .where(
                ReviewSchedule.user_id == user_id,
                ReviewSchedule.course_id.in_(course_ids),
                ReviewSchedule.content_version_id.in_(version_ids),
                ReviewSchedule.course_path_binding_id.in_(binding_ids),
                ReviewSchedule.due_at <= datetime.now(UTC),
                ReviewSchedule.status == "scheduled",
            )
            .order_by(ReviewSchedule.due_at)
        )
    )
    blocks = list(
        db.scalars(
            select(TeachingContentBlock).where(
                TeachingContentBlock.content_version_id.in_(version_ids),
                TeachingContentBlock.review_status == "approved",
                TeachingContentBlock.payload["practice_role"].as_string() == "delayed_review",
            )
        )
    )
    submitted_revision = (
        select(func.max(ExamPracticeSubmission.revision))
        .where(
            ExamPracticeSubmission.attempt_id == ExamPracticeAttempt.id,
            ExamPracticeSubmission.user_id == user_id,
            ExamPracticeSubmission.course_id == ExamPracticeAttempt.course_id,
            ExamPracticeSubmission.content_version_id == ExamPracticeAttempt.content_version_id,
            # Both supported PostgreSQL and SQLite accept dynamic keys with ->>.
            ExamPracticeSubmission.answers_snapshot.op("->>")(
                ExamPracticeDraftRevision.changed_source_id
            ).is_not(None),
        )
        .correlate(ExamPracticeAttempt, ExamPracticeDraftRevision)
        .scalar_subquery()
    )
    pending_question = exists(
        select(ExamPracticeDraftRevision.id)
        .where(
            ExamPracticeDraftRevision.attempt_id == ExamPracticeAttempt.id,
            ExamPracticeDraftRevision.user_id == user_id,
            ExamPracticeDraftRevision.revision > func.coalesce(submitted_revision, -1),
        )
        .correlate(ExamPracticeAttempt)
    )
    ranked_drafts = (
        select(
            ExamPracticeAttempt.id.label("id"),
            func.row_number()
            .over(
                partition_by=(ExamPracticeAttempt.course_id, ExamPracticeAttempt.binding_id),
                order_by=(ExamPracticeAttempt.updated_at.desc(), ExamPracticeAttempt.id.desc()),
            )
            .label("row_rank"),
        )
        .where(
            ExamPracticeAttempt.user_id == user_id,
            ExamPracticeAttempt.course_id.in_(course_ids),
            ExamPracticeAttempt.content_version_id.in_(version_ids),
            ExamPracticeAttempt.binding_id.in_(binding_ids),
            or_(ExamPracticeAttempt.status == "draft", pending_question),
        )
        .subquery()
    )
    exam_drafts = list(
        db.scalars(
            select(ExamPracticeAttempt)
            .join(
                ranked_drafts,
                ranked_drafts.c.id == ExamPracticeAttempt.id,
            )
            .where(ranked_drafts.c.row_rank == 1)
            .options(
                load_only(
                    ExamPracticeAttempt.id,
                    ExamPracticeAttempt.course_id,
                    ExamPracticeAttempt.content_version_id,
                    ExamPracticeAttempt.binding_id,
                )
            )
        )
    )
    return LessonNextPreload(rows, facts, attempts, reviews, blocks, exam_drafts)


def lesson_next_action(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    version_id: str,
    binding_id: str,
    stage_source_ids: tuple[str, ...],
    continue_target: LearningContinueTargetRead | None,
    preload: LessonNextPreload | None = None,
    path_type: str = "beginner",
    version_label: str = "",
) -> tuple[LearningNextActionRead | None, list[LessonPracticeEvidenceRead]]:
    data = preload or load_lesson_next_preload(db, user_id, [version_id], [course_id], [binding_id])
    rows = [
        (point, stage)
        for point, stage in data.points
        if point.content_version_id == version_id and stage in stage_source_ids
    ]
    if not rows:
        return None, []
    points = {point.source_id: (point, stage) for point, stage in rows}

    def valid_attempt_stage(stage_id: str) -> bool:
        if stage_id in stage_source_ids:
            return True
        if path_type != "final_review":
            return False
        if stage_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
            return True
        return stage_id in {
            f"{FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX}{point.chapter_order}"
            for point, _ in rows
            if point.chapter_order is not None
        }

    def url(point_id: str, *, block: str | None = None) -> str:
        query = urlencode(
            {"courseId": course_id, "stageId": points[point_id][1], "pathType": path_type}
        )
        target = f"/learn/points/{point_id}?{query}"
        return f"{target}#teaching-block-{block}" if block else target

    def attempt_url(attempt: StageAttempt) -> str:
        query = {
            "courseId": course_id,
            "version": version_id,
            "pathType": path_type,
            "mode": "stage",
        }
        if path_type == "final_review":
            if attempt.stage_source_id == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID:
                query["mode"] = "final_review"
            elif attempt.stage_source_id.startswith(FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX):
                query.update(
                    mode="chapter_practice",
                    chapterOrder=attempt.stage_source_id.removeprefix(
                        FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX
                    ),
                    questionCount=str(len(attempt.question_source_ids)),
                )
        return f"/learn/practice/{attempt.stage_source_id}?{urlencode(query)}"

    facts = [
        fact
        for fact in data.practice_facts
        if fact.course_id == course_id
        and fact.version_id == version_id
        and fact.binding_id == binding_id
        and fact.path_type == path_type
    ]
    grouped: dict[str, list[CheckpointFact]] = {}
    for fact in facts:
        point_id = fact.point_id
        if point_id in points:
            grouped.setdefault(point_id, []).append(fact)
    evidence = []
    for point_id, history in grouped.items():
        evidence.append(
            LessonPracticeEvidenceRead(
                knowledge_point_source_id=point_id,
                title=points[point_id][0].name,
                target_url=url(point_id),
                completed_count=len(history),
                independent_transfer_count=sum(fact.independent_transfer for fact in history),
                delayed_review_count=sum(fact.delayed_passed for fact in history),
                path_type=path_type,
                content_version_label=version_label,
            )
        )
    active = next(
        (
            item
            for item in data.attempts
            if item.course_id == course_id
            and item.content_version_id == version_id
            and item.course_path_binding_id == binding_id
            and valid_attempt_stage(item.stage_source_id)
            and item.path_type == path_type
            and item.completed_at is None
        ),
        None,
    )
    if active:
        return LearningNextActionRead(
            kind="resume",
            title="继续未完成的作答",
            reason="接着完成上一次的阶段练习。",
            target_url=attempt_url(active),
        ), evidence
    if path_type == "exam_408":
        pending_draft = next(
            (
                item
                for item in data.exam_drafts
                if item.course_id == course_id
                and item.content_version_id == version_id
                and item.binding_id == binding_id
            ),
            None,
        )
        if pending_draft:
            query = urlencode({"courseId": course_id, "attempt": pending_draft.id})
            return LearningNextActionRead(
                kind="resume",
                title="继续未提交的真题作答",
                reason="接着完成已保存的真题草稿。",
                target_url=f"/learn/408/practice?{query}",
            ), evidence
    due = next(
        (
            item
            for item in data.reviews
            if item.course_id == course_id
            and item.content_version_id == version_id
            and item.course_path_binding_id == binding_id
        ),
        None,
    )
    if due and due.knowledge_point_source_id in points:
        return LearningNextActionRead(
            kind="review",
            title="复习一个到期知识点",
            reason=points[due.knowledge_point_source_id][0].name,
            target_url=url(due.knowledge_point_source_id),
        ), evidence
    # Delayed practice stays separate from the formal review ladder.
    now = datetime.now(UTC)
    for point_id, history in grouped.items():
        first = min(fact.first_at for fact in history)
        answered = {fact.block_id for fact in history}
        if now - first < timedelta(hours=24):
            continue
        delayed_blocks = [
            block
            for block in data.delayed_blocks
            if block.content_version_id == version_id
            and block.knowledge_point_id == points[point_id][0].id
        ]
        for block in delayed_blocks:
            if (
                isinstance(block.payload, dict)
                and block.payload.get("practice_role") == "delayed_review"
                and block.source_id not in answered
            ):
                return LearningNextActionRead(
                    kind="review",
                    title="隔一天，换道题检验记忆",
                    reason=points[point_id][0].name,
                    target_url=url(point_id, block=block.source_id),
                ), evidence
    for point_id, history in sorted(
        grouped.items(), key=lambda item: max(fact.first_at for fact in item[1]), reverse=True
    ):
        if any(fact.latest_correct is False for fact in history):
            return LearningNextActionRead(
                kind="remediate",
                title="补清刚才混淆的一点",
                reason=points[point_id][0].name,
                target_url=url(point_id),
            ), evidence
    latest_stages: dict[tuple[str, str], StageAttempt] = {}
    for attempt in data.attempts:
        if (
            attempt.course_id == course_id
            and attempt.content_version_id == version_id
            and attempt.course_path_binding_id == binding_id
            and valid_attempt_stage(attempt.stage_source_id)
            and attempt.path_type == path_type
        ):
            latest_stages.setdefault((attempt.path_type, attempt.stage_source_id), attempt)
    needs_remediation = next(
        (item for item in latest_stages.values() if item.passed is False), None
    )
    if needs_remediation:
        return LearningNextActionRead(
            kind="remediate",
            title="按阶段结果补清薄弱点",
            reason="先回看错因和补学建议，再按现有规则决定是否重测。",
            target_url=attempt_url(needs_remediation),
        ), evidence
    if continue_target:
        continuing_point = continue_target.knowledge_point_source_id
        if (
            continuing_point is not None
            and continuing_point in points
            and any(fact.transfer_passed for fact in grouped.get(continuing_point, []))
        ):
            ordered = list(points)
            index = ordered.index(continuing_point)
            if index + 1 < len(ordered):
                next_id = ordered[index + 1]
                return LearningNextActionRead(
                    kind="next",
                    title="开始下一课",
                    reason=points[next_id][0].name,
                    target_url=url(next_id),
                ), evidence
        return LearningNextActionRead(
            kind="continue",
            title="继续上次阅读",
            reason="从保存的位置继续，读完后试着独立解决一道新题。",
            target_url=continue_target.url,
        ), evidence
    first_id = next(iter(points))
    return LearningNextActionRead(
        kind="start_first",
        title="开始第一课" if path_type == "beginner" else "开始这条学习路线",
        reason=(
            "先学会区分电脑哪些事由操作系统负责，哪些由应用负责。"
            if path_type == "beginner"
            else points[first_id][0].name
        ),
        target_url=url(first_id),
    ), evidence


def preferred_next_action(
    actions: list[tuple[str, LearningNextActionRead | None]],
    selected_path: str,
) -> LearningNextActionRead | None:
    """One task across paths; selected route breaks equally urgent ties."""
    priorities = {
        "resume": 0,
        "review": 1,
        "remediate": 2,
        "continue": 3,
        "next": 4,
        "start_first": 5,
    }
    visible = [(path, action) for path, action in actions if action is not None]
    visible.sort(key=lambda item: (priorities[item[1].kind], item[0] != selected_path))
    return visible[0][1] if visible else None
