from __future__ import annotations

import json

import pytest

from os_agent_system.modules.learning.schemas import (
    ConfusablePointRead,
    KnowledgePointLearningOrderRead,
    KnowledgePointNavigationRead,
    KnowledgePointNeighborRead,
)
from os_agent_system.modules.qa.evidence import (
    EvidenceBuildError,
    build_evidence_packet,
)
from os_agent_system.modules.qa.source_retrieval import SourceExcerpt


def _point_fixture(
    *,
    source_reference: str = "OS2 第二章 · 进程控制块",
    learning_objective: str | None = "能解释 PCB 为什么是进程管理的核心数据结构。",
    beginner_explanation: str | None = "PCB 可以先理解为进程的管理档案。",
    with_confusable: bool = False,
) -> KnowledgePointNavigationRead:
    return KnowledgePointNavigationRead(
        course_id="course-1",
        content_version_id="version-1",
        content_version_label="v1.9",
        stage_source_id="STG-02-1",
        source_id="KP-02-040",
        name="进程控制块",
        aliases=["PCB", "Process Control Block"],
        chapter="进程与线程",
        learning_unit="进程的描述",
        position=4,
        source_reference=source_reference,
        learning_objective=learning_objective,
        mastery_requirement="能够说明 PCB 保存哪些进程管理信息。",
        teaching_scope="本校课程中的进程描述与控制。",
        beginner_explanation=beginner_explanation,
        reinforcement_explanation=(
            "操作系统通过 PCB 保存标识、状态、现场和资源等管理信息。"
        ),
        exam_extension=None,
        learning_order=KnowledgePointLearningOrderRead(
            required_predecessors=[
                KnowledgePointNeighborRead(
                    source_id="KP-02-039",
                    name="进程",
                )
            ],
            recommended_predecessor=KnowledgePointNeighborRead(
                source_id="KP-02-038",
                name="程序",
            ),
        ),
        confusable_points=(
            [
                ConfusablePointRead(
                    source_id="KP-02-043",
                    relation_source_id="REL-CONFUSABLE-001",
                    name="线程",
                    core_difference="进程拥有资源，线程承担执行与调度。",
                    current_point_explanation="PCB 记录进程级资源与状态。",
                    counterpart_explanation="线程保存自己的执行现场。",
                    judgment_tip="题干强调资源归属时看进程，强调执行线索时看线程。",
                    source_reference="课程资料: OS2 第二章第 967—1010 行",
                    comparison_version="2026-08-03-confusable-v1",
                )
            ]
            if with_confusable
            else []
        ),
        previous_point=KnowledgePointNeighborRead(
            source_id="KP-02-037",
            name="仅用于导航的上一知识点正文",
        ),
        next_point=KnowledgePointNeighborRead(
            source_id="KP-02-041",
            name="另一知识点的讲解",
        ),
    )


def test_packet_contains_only_approved_current_point_evidence_in_stable_order() -> None:
    first = build_evidence_packet(_point_fixture())
    repeated = build_evidence_packet(_point_fixture())

    assert first == repeated
    assert first.course_id == "course-1"
    assert first.stage_source_id == "STG-02-1"
    assert first.point_source_id == "KP-02-040"
    assert first.content_version_id == "version-1"
    assert first.content_version_label == "v1.9"
    assert [item.evidence_id for item in first.items] == [
        "E01",
        "E02",
        "E03",
        "E04",
        "E05",
        "E06",
        "E07",
        "E08",
        "E09",
    ]
    assert [item.kind for item in first.items] == [
        "identity",
        "learning_objective",
        "mastery_requirement",
        "teaching_scope",
        "beginner_explanation",
        "reinforcement_explanation",
        "required_predecessor",
        "recommended_predecessor",
        "provenance",
    ]
    assert all(item.content_version_id == "version-1" for item in first.items)
    assert all(len(item.content_sha256) == 64 for item in first.items)

    prompt_text = json.dumps(first.prompt_payload(), ensure_ascii=False)
    assert "进程控制块" in prompt_text
    assert "进程的管理档案" in prompt_text
    assert "另一知识点的讲解" not in prompt_text
    assert "仅用于导航的上一知识点正文" not in prompt_text


def test_packet_omits_empty_optional_content_without_creating_numbering_gaps() -> None:
    packet = build_evidence_packet(
        _point_fixture(
            learning_objective="  \r\n  ",
            beginner_explanation=None,
        )
    )

    assert [item.evidence_id for item in packet.items] == [
        f"E{index:02d}" for index in range(1, len(packet.items) + 1)
    ]
    assert "learning_objective" not in {item.kind for item in packet.items}
    assert "beginner_explanation" not in {item.kind for item in packet.items}


@pytest.mark.parametrize(
    "unsafe_value",
    [
        "/Users/learner/private/source.xlsx",
        "C:\\Users\\yuqi\\private\\source.xlsx",
        "file:///Users/learner/private/source.xlsx",
    ],
)
def test_packet_rejects_unsafe_source_reference(unsafe_value: str) -> None:
    with pytest.raises(EvidenceBuildError, match="unsafe_source_reference"):
        build_evidence_packet(_point_fixture(source_reference=unsafe_value))


def test_prompt_payload_omits_internal_identifiers_and_metadata_fields() -> None:
    packet = build_evidence_packet(_point_fixture())

    assert packet.prompt_payload()
    assert all(
        set(item) <= {"evidence_id", "kind", "text", "redirect_name"}
        for item in packet.prompt_payload()
    )
    prompt_text = json.dumps(packet.prompt_payload(), ensure_ascii=False)
    assert "course-1" not in prompt_text
    assert "version-1" not in prompt_text
    assert "STG-02-1" not in prompt_text
    assert "KP-" not in prompt_text
    assert "OS2 第二章" in prompt_text
    assert "v1.9" in prompt_text


def test_confusable_comparison_keeps_verified_relation_metadata_out_of_prompt() -> None:
    packet = build_evidence_packet(_point_fixture(with_confusable=True))

    comparison = next(
        item for item in packet.items if item.kind == "confusable_comparison"
    )
    assert comparison.redirect_source_id == "KP-02-043"
    assert comparison.redirect_name == "线程"
    assert comparison.relation_source_id == "REL-CONFUSABLE-001"
    assert comparison.source_reference == "课程资料: OS2 第二章第 967—1010 行"
    assert comparison.text == (
        "易混淆对象: 线程。\n"
        "核心区别: 进程拥有资源，线程承担执行与调度。\n"
        "当前概念: PCB 记录进程级资源与状态。\n"
        "对照概念: 线程保存自己的执行现场。\n"
        "实际判断: 题干强调资源归属时看进程，强调执行线索时看线程。\n"
        "辨析版本: 2026-08-03-confusable-v1。"
    )
    assert packet.items[-1].kind == "provenance"

    prompt_text = json.dumps(packet.prompt_payload(), ensure_ascii=False)
    assert "线程" in prompt_text
    assert "KP-02-043" not in prompt_text
    assert "REL-CONFUSABLE-001" not in prompt_text


def test_packet_appends_only_selected_source_excerpts_before_provenance() -> None:
    selected = (
        SourceExcerpt(
            chunk_index=2,
            text="系统利用 PCB 控制和管理进程。",
            source_reference="OS2第二章 · 全文关键词定位，第65行",
            content_sha256="a" * 64,
        ),
        SourceExcerpt(
            chunk_index=4,
            text="创建进程的实质是创建对应的 PCB。",
            source_reference="OS2第二章 · 全文关键词定位，第65行",
            content_sha256="b" * 64,
        ),
    )

    packet = build_evidence_packet(_point_fixture(), source_excerpts=selected)

    source_items = [item for item in packet.items if item.kind == "source_excerpt"]
    assert [item.text for item in source_items] == [
        "系统利用 PCB 控制和管理进程。",
        "创建进程的实质是创建对应的 PCB。",
    ]
    assert [item.label for item in source_items] == [
        "当前知识点: 审核原文片段 2",
        "当前知识点: 审核原文片段 4",
    ]
    assert {
        item.source_reference for item in source_items
    } == {"OS2第二章 · 全文关键词定位，第65行"}
    assert all(item.content_version_id == "version-1" for item in source_items)
    assert packet.items[-1].kind == "provenance"
