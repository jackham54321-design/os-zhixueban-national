from __future__ import annotations

import hashlib
import re

from os_agent_system.modules.learning.schemas import KnowledgePointNavigationRead
from os_agent_system.modules.qa.schemas import EvidenceItem, EvidencePacket
from os_agent_system.modules.qa.source_retrieval import SourceExcerpt

FILE_URI_PATTERN = re.compile(r"file://", re.IGNORECASE)
WINDOWS_PATH_PATTERN = re.compile(
    r"(?:^|[\s('\"\uFF1A])(?:[A-Za-z]:[\\/])"
)
UNIX_PATH_PATTERN = re.compile(
    r"(?:^|[\s('\"\uFF1A])/(?:[^/\s]+/)+[^/\s]+"
)


class EvidenceBuildError(ValueError):
    """Raised when approved content cannot safely enter a model evidence packet."""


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


def build_evidence_packet(
    point: KnowledgePointNavigationRead,
    *,
    source_excerpts: tuple[SourceExcerpt, ...] = (),
) -> EvidencePacket:
    source_reference = _normalize_text(point.source_reference)
    _ensure_safe(source_reference)
    items: list[EvidenceItem] = []

    def add_item(
        *,
        kind: str,
        label: str,
        text: str | None,
        redirect_source_id: str | None = None,
        redirect_name: str | None = None,
        relation_source_id: str | None = None,
        item_source_reference: str | None = None,
    ) -> None:
        if text is None:
            return
        text = _normalize_text(text)
        if not text:
            return
        _ensure_safe(text)
        resolved_source_reference = _normalize_text(
            item_source_reference or source_reference
        )
        _ensure_safe(resolved_source_reference)
        items.append(
            EvidenceItem(
                evidence_id=f"E{len(items) + 1:02d}",
                kind=kind,
                label=label,
                text=text,
                source_reference=resolved_source_reference,
                content_version_id=point.content_version_id,
                content_version_label=point.content_version_label,
                content_sha256=_content_sha256(text),
                redirect_source_id=redirect_source_id,
                redirect_name=redirect_name,
                relation_source_id=relation_source_id,
            )
        )

    add_item(
        kind="identity",
        label="当前知识点: 名称与别名",
        text=(
            f"知识点: {point.name}。"
            + (
                f"规范别名: {'、'.join(point.aliases)}。"
                if point.aliases
                else ""
            )
        ),
    )
    add_item(
        kind="learning_objective",
        label="当前知识点: 学习目标",
        text=point.learning_objective,
    )
    add_item(
        kind="mastery_requirement",
        label="当前知识点: 掌握要求",
        text=point.mastery_requirement,
    )
    add_item(
        kind="teaching_scope",
        label="当前知识点: 教学范围",
        text=point.teaching_scope,
    )
    add_item(
        kind="beginner_explanation",
        label="当前知识点: 通俗讲解",
        text=point.beginner_explanation,
    )
    add_item(
        kind="reinforcement_explanation",
        label="当前知识点: 课程表述",
        text=point.reinforcement_explanation,
    )
    for predecessor in point.learning_order.required_predecessors:
        add_item(
            kind="required_predecessor",
            label="当前路线: 正式前置",
            text=f"学习当前知识点前需要先掌握: {predecessor.name}。",
            redirect_source_id=predecessor.source_id,
            redirect_name=predecessor.name,
        )
    recommended = point.learning_order.recommended_predecessor
    if recommended is not None:
        add_item(
            kind="recommended_predecessor",
            label="当前路线: 推荐衔接",
            text=f"当前路线建议从“{recommended.name}”接着学习。",
            redirect_source_id=recommended.source_id,
            redirect_name=recommended.name,
        )
    for comparison in point.confusable_points:
        add_item(
            kind="confusable_comparison",
            label=f"易混淆辨析: {point.name}与{comparison.name}",
            text=(
                f"易混淆对象: {comparison.name}。\n"
                f"核心区别: {comparison.core_difference}\n"
                f"当前概念: {comparison.current_point_explanation}\n"
                f"对照概念: {comparison.counterpart_explanation}\n"
                f"实际判断: {comparison.judgment_tip}\n"
                f"辨析版本: {comparison.comparison_version}。"
            ),
            redirect_source_id=comparison.source_id,
            redirect_name=comparison.name,
            relation_source_id=comparison.relation_source_id,
            item_source_reference=comparison.source_reference,
        )
    for excerpt in source_excerpts:
        add_item(
            kind="source_excerpt",
            label=f"当前知识点: 审核原文片段 {excerpt.chunk_index}",
            text=excerpt.text,
            item_source_reference=excerpt.source_reference,
        )
    add_item(
        kind="provenance",
        label="当前知识点: 来源与版本",
        text=(
            f"内容版本: {point.content_version_label}。"
            f"课程来源: {source_reference}。"
        ),
    )

    return EvidencePacket(
        course_id=point.course_id,
        stage_source_id=point.stage_source_id,
        point_source_id=point.source_id,
        point_name=point.name,
        content_version_id=point.content_version_id,
        content_version_label=point.content_version_label,
        items=tuple(items),
    )
