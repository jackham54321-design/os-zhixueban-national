from __future__ import annotations

import hashlib

from os_agent_system.modules.learning.schemas import (
    LearningRecordRead,
    LearningReviewScheduleListRead,
)
from os_agent_system.modules.qa.evidence import (
    FILE_URI_PATTERN,
    UNIX_PATH_PATTERN,
    WINDOWS_PATH_PATTERN,
    EvidenceBuildError,
)
from os_agent_system.modules.qa.schemas import EvidenceItem, EvidencePacket

RECORD_PACKET_SCOPE = "learning-record"
RECORD_SOURCE_REFERENCE = "学习档案当前版本"
STAGE_STATUS_ZH = {
    "not_started": "未开始",
    "in_progress": "进行中",
    "needs_remediation": "需要补弱",
    "exhausted": "重测机会已用完",
    "passed": "已通过",
}


def _normalize_text(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def _ensure_safe(value: str) -> None:
    if (
        FILE_URI_PATTERN.search(value)
        or WINDOWS_PATH_PATTERN.search(value)
        or UNIX_PATH_PATTERN.search(value)
    ):
        raise EvidenceBuildError("unsafe_source_reference")


def _content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_record_evidence_packet(
    record: LearningRecordRead,
    due_reviews: LearningReviewScheduleListRead,
) -> EvidencePacket:
    items: list[EvidenceItem] = []

    def add_item(*, kind: str, label: str, text: str) -> None:
        normalized = _normalize_text(text)
        if not normalized:
            return
        _ensure_safe(normalized)
        items.append(
            EvidenceItem(
                evidence_id=f"E{len(items) + 1:02d}",
                kind=kind,
                label=label,
                text=normalized,
                source_reference=RECORD_SOURCE_REFERENCE,
                content_version_id=record.content_version_id,
                content_version_label=record.content_version_label,
                content_sha256=_content_sha256(normalized),
            )
        )

    summary = record.summary
    add_item(
        kind="record_summary",
        label="学习档案摘要",
        text=(
            f"当前档案共 {summary.stage_count} 个阶段，已通过 "
            f"{summary.passed_stage_count} 个，正式尝试 {summary.attempt_count} 次，"
            f"有掌握证据的知识点 {summary.evidenced_knowledge_point_count} 个，"
            f"{summary.open_wrong_question_count} 道未解决错题。"
        ),
    )
    add_item(
        kind="record_wrong_book_count",
        label="未解决错题数量",
        text=(
            f"{summary.open_wrong_question_count} 道未解决错题。"
            "只报告数量，不包含题目内容。"
        ),
    )
    for stage in record.stages:
        score_text = (
            "还没有得分"
            if stage.latest_score is None
            else f"最近得分 {round(stage.latest_score * 100)}%"
        )
        add_item(
            kind="record_stage",
            label=f"阶段 {stage.stage_order}",
            text=(
                f"第 {stage.stage_order} 阶段《{stage.chapter}》: "
                f"{STAGE_STATUS_ZH[stage.status]}，正式尝试 {stage.attempts_used} 次。"
                f"{score_text}。"
            ),
        )
    for task in record.next_tasks:
        add_item(
            kind="record_next_task",
            label="下一步任务",
            text=f"下一步任务: {task.title}。理由: {task.reason}。",
        )
    for item in due_reviews.items:
        if not item.content_version_is_current:
            continue
        add_item(
            kind="record_due_review",
            label="到期复习",
            text=f"到期复习: {item.title}，间隔 {item.interval_days} 天。",
        )
    return EvidencePacket(
        course_id=record.course_id,
        stage_source_id=RECORD_PACKET_SCOPE,
        point_source_id=RECORD_PACKET_SCOPE,
        point_name="学习档案",
        content_version_id=record.content_version_id,
        content_version_label=record.content_version_label,
        items=tuple(items),
    )
