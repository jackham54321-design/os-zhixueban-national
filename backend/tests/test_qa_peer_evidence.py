from __future__ import annotations

import pytest

from os_agent_system.modules.content.models import ContentVersion, KnowledgePoint, LayeredContent
from os_agent_system.modules.qa.record_course_evidence import merge_peer_hits_into_packet
from os_agent_system.modules.qa.record_course_retrieval import RecordCourseHit
from os_agent_system.modules.qa.schemas import EvidenceItem, EvidencePacket


def _packet() -> EvidencePacket:
    return EvidencePacket(
        course_id="course", stage_source_id="STG-01-1", point_source_id="KP-01-029",
        point_name="操作系统是谁\uFF1A资源管家与用户助手", content_version_id="version",
        content_version_label="original-intro", items=(
            EvidenceItem(evidence_id="E01", kind="beginner_explanation",
                label="当前知识点: 通俗讲解", text="操作系统统一管理处理器、内存等资源。",
                source_reference="原创课程", content_version_id="version",
                content_version_label="original-intro", content_sha256="a" * 64),
        ),
    )


def _hit(name: str, aliases: list[str] | None = None) -> RecordCourseHit:
    point = KnowledgePoint(id="peer", source_id="KP-05-017", name=name,
        content_version_id="version", review_status="approved", aliases=aliases or [],
        raw_data={})
    layered = LayeredContent(knowledge_point_id="peer", content_version_id="version",
        source_id="LC-PEER", review_status="approved",
        beginner_explanation="LATER-THRASHING-MARKER\uFF1A内存资源紧张时可能频繁换页。")
    return RecordCourseHit(point, layered, "STG-05-4", score=20)


def _merge(question: str, hit: RecordCourseHit) -> EvidencePacket:
    return merge_peer_hits_into_packet(_packet(), (hit,), question=question,
        content_version=ContentVersion(id="version", label="original-intro"),
        exclude_source_id="KP-01-029")


def test_intro_resource_question_does_not_import_incidental_memory_hit() -> None:
    packet = _merge(
        "为什么在电脑上同时打开多个应用时，需要操作系统来分配资源\uFF1F请用一个生活例子解释。",
        _hit("工作集与抖动\uFF1A内存忙到只剩搬家", ["工作集", "抖动"]))
    assert packet == _packet()
    assert "LATER-THRASHING-MARKER" not in str(packet.prompt_payload())


def test_explicit_peer_concept_still_gets_approved_evidence() -> None:
    packet = _merge("什么是抖动，它和内存管理有什么关系\uFF1F",
        _hit("工作集与抖动\uFF1A内存忙到只剩搬家", ["工作集", "抖动"]))
    assert "LATER-THRASHING-MARKER" in str(packet.prompt_payload())
    assert packet.items[0] == _packet().items[0]
    assert len({item.evidence_id for item in packet.items}) == len(packet.items)


def test_ascii_peer_alias_does_not_match_inside_an_unrelated_word() -> None:
    assert _merge("这个cost代表什么\uFF1F", _hit("操作系统", ["OS"])) == _packet()
    assert len(_merge("OS怎样分配资源\uFF1F", _hit("操作系统", ["OS"])).items) > 1


def test_compound_teaching_title_allows_requested_concept_without_description() -> None:
    packet = _merge("用户态为什么不能执行特权指令\uFF1F",
        _hit("用户态、内核态与特权指令\uFF1A权限不是摆设"))
    assert len(packet.items) > 1


def test_name_descriptive_suffix_does_not_trigger_peer_inclusion() -> None:
    packet = _merge("请解释为什么内存忙到只剩搬家。",
        _hit("工作集与抖动\uFF1A内存忙到只剩搬家"))
    assert packet == _packet()


@pytest.mark.parametrize(("name", "question"), [
    ("进程控制\uFF1A创建、终止、阻塞与唤醒", "阻塞和唤醒有什么区别?"),
    ("进程状态\uFF1A运行、就绪、阻塞", "运行和就绪有什么区别?"),
    ("进程通信\uFF1A共享存储、消息与管道", "共享存储和消息传递有什么区别?"),
])
def test_real_teaching_title_concept_lists_remain_available(name: str, question: str) -> None:
    assert len(_merge(question, _hit(name)).items) > 1
