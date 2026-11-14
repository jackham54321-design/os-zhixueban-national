from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import replace

from os_agent_system.modules.content.models import ContentVersion
from os_agent_system.modules.qa.evidence import (
    FILE_URI_PATTERN,
    UNIX_PATH_PATTERN,
    WINDOWS_PATH_PATTERN,
    EvidenceBuildError,
)
from os_agent_system.modules.qa.record_course_retrieval import RecordCourseHit
from os_agent_system.modules.qa.schemas import EvidenceItem, EvidencePacket
from os_agent_system.modules.qa.source_retrieval import (
    SOURCE_MATERIAL_RAW_KEY,
    retrieve_source_excerpts,
    source_excerpts_from_payload,
)

RECORD_COURSE_PACKET_SCOPE = "record-course-qa"
MAX_SOURCE_EXCERPTS = 3
NO_HIT_BOUNDARY = (
    "当前课程资料没有匹配到相关知识点。可以换个说法，或打开某个知识点页使用答疑卡。"
)
PROGRESS_BOUNDARY = (
    "这个问题问的是你的学习情况。请使用本页的学习情况问答，这里只回答操作系统知识。"
)
QA_SCOPE_BLOCK_BOUNDARY = (
    "这个问题超出当前课程已批准阶段中的知识点。请打开对应知识点页，或换一个当前课程范围内的问题。"
)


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


def build_empty_record_course_packet(
    *,
    course_id: str,
    content_version: ContentVersion,
) -> EvidencePacket:
    return EvidencePacket(
        course_id=course_id,
        stage_source_id=RECORD_COURSE_PACKET_SCOPE,
        point_source_id=RECORD_COURSE_PACKET_SCOPE,
        point_name="课程知识",
        content_version_id=content_version.id,
        content_version_label=content_version.label,
        items=(),
    )


def build_record_course_evidence_packet(
    *,
    course_id: str,
    content_version: ContentVersion,
    question: str,
    hits: tuple[RecordCourseHit, ...],
) -> EvidencePacket:
    items: list[EvidenceItem] = []
    remaining_excerpts = MAX_SOURCE_EXCERPTS

    def add_item(
        *,
        kind: str,
        label: str,
        text: str | None,
        source_reference: str,
        redirect_source_id: str | None = None,
        redirect_name: str | None = None,
        redirect_stage_source_id: str | None = None,
    ) -> None:
        if text is None:
            return
        normalized = _normalize_text(text)
        if not normalized:
            return
        _ensure_safe(normalized)
        reference = _normalize_text(source_reference)
        _ensure_safe(reference)
        items.append(
            EvidenceItem(
                evidence_id=f"E{len(items) + 1:02d}",
                kind=kind,
                label=label,
                text=normalized,
                source_reference=reference,
                content_version_id=content_version.id,
                content_version_label=content_version.label,
                content_sha256=_content_sha256(normalized),
                redirect_source_id=redirect_source_id,
                redirect_name=redirect_name,
                redirect_stage_source_id=redirect_stage_source_id,
            )
        )

    for hit in hits:
        source_reference = "已批准课程讲解"
        add_item(
            kind="identity",
            label=f"{hit.point.name}: 名称与别名",
            text=(
                f"知识点: {hit.point.name}。"
                + (
                    f"规范别名: {'、'.join(hit.point.aliases)}。"
                    if hit.point.aliases
                    else ""
                )
            ),
            source_reference=source_reference,
            redirect_source_id=hit.point.source_id,
            redirect_name=hit.point.name,
            redirect_stage_source_id=hit.stage_source_id,
        )
        add_item(
            kind="learning_objective",
            label=f"{hit.point.name}: 学习目标",
            text=hit.point.learning_objective,
            source_reference=source_reference,
        )
        add_item(
            kind="beginner_explanation",
            label=f"{hit.point.name}: 通俗讲解",
            text=hit.layered.beginner_explanation,
            source_reference=source_reference,
        )
        add_item(
            kind="reinforcement_explanation",
            label=f"{hit.point.name}: 课程表述",
            text=hit.layered.reinforcement_explanation,
            source_reference=source_reference,
        )
        if remaining_excerpts > 0:
            excerpts = retrieve_source_excerpts(
                question,
                source_excerpts_from_payload(
                    hit.point.raw_data.get(SOURCE_MATERIAL_RAW_KEY)
                ),
                limit=remaining_excerpts,
            )
            remaining_excerpts -= len(excerpts)
            for excerpt in excerpts:
                add_item(
                    kind="source_excerpt",
                    label=f"{hit.point.name}: 审核原文片段 {excerpt.chunk_index}",
                    text=excerpt.text,
                    source_reference=excerpt.source_reference,
                )

    if not items:
        raise EvidenceBuildError("qa_context_invalid")

    first = hits[0]
    return EvidencePacket(
        course_id=course_id,
        stage_source_id=first.stage_source_id,
        point_source_id=first.point.source_id,
        point_name=first.point.name,
        content_version_id=content_version.id,
        content_version_label=content_version.label,
        items=tuple(items),
    )


def merge_peer_hits_into_packet(
    packet: EvidencePacket,
    hits: tuple[RecordCourseHit, ...],
    *,
    question: str,
    content_version: ContentVersion,
    exclude_source_id: str,
) -> EvidencePacket:
    normalized_question = unicodedata.normalize("NFKC", question).casefold()

    def requested_peer(hit: RecordCourseHit) -> bool:
        for raw_name in (hit.point.name, *(hit.point.aliases or ())):
            title = unicodedata.normalize("NFKC", raw_name).strip().casefold()
            head, separator, suffix = title.partition(":")
            concepts = head
            if separator and re.search(r"、|与|和|及", suffix):
                concepts += "、" + suffix
            for name in re.split(r"、|与|和|及", concepts):
                name = name.strip()
                if len(name) < 2:
                    continue
                pattern = re.escape(name)
                if name[0].isascii() and name[0].isalnum():
                    pattern = r"(?<![a-z0-9_])" + pattern
                if name[-1].isascii() and name[-1].isalnum():
                    pattern += r"(?![a-z0-9_])"
                if re.search(pattern, normalized_question):
                    return True
        return False

    peer_hits = tuple(
        hit for hit in hits
        if hit.point.source_id != exclude_source_id and requested_peer(hit)
    )
    if not peer_hits:
        return packet
    extra = build_record_course_evidence_packet(
        course_id=packet.course_id,
        content_version=content_version,
        question=question,
        hits=peer_hits,
    )
    merged = list(packet.items)
    seen = {(item.kind, item.text) for item in merged}
    for item in extra.items:
        key = (item.kind, item.text)
        if key in seen:
            continue
        seen.add(key)
        merged.append(replace(item, evidence_id=f"E{len(merged) + 1:02d}"))
    return replace(packet, items=tuple(merged))

