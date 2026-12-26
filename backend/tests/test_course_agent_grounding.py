# Unicode math and Chinese punctuation match the real teaching material.
# ruff: noqa: RUF001
import json

import pytest

from os_agent_system.modules.qa.course_agent_contract import (
    AgentAsk,
    AgentEvidence,
    AgentPage,
    answer_purpose,
    validate_agent_answer,
)


def candidate(text: str, kind: str = "course", ids: tuple[str, ...] = ("E001",)) -> str:
    return json.dumps(
        {
            "schema_version": "course-agent-v1",
            "paragraphs": [
                {"kind": kind, "text": text, "evidence_ids": ids},
            ],
            "resource_ids": [],
            "suggestions": [],
        }
    )


def evidence(identifier: str, text: str) -> AgentEvidence:
    return AgentEvidence(
        id=identifier,
        label="课程摘录",
        text=text,
        source="合成测试资料",
        url="/learn/points/test",
        version="test",
    )


@pytest.mark.parametrize("name", ["`printf`", "printf()"])
def test_generic_system_call_evidence_does_not_support_an_invented_concrete_api(name):
    # Real smoke failure: a general output-system-call example was extended to printf.
    text = f"用户接口中的系统调用让程序只需发出请求，如{name}，内核便完成输出。"
    with pytest.raises(ValueError, match="course_code_reference_without_evidence"):
        validate_agent_answer(
            candidate(text), [evidence("E001", "程序通过系统调用请求内核完成输出。")], []
        )


def test_an_uncited_other_excerpt_cannot_support_a_named_api():
    with pytest.raises(ValueError, match="course_code_reference_without_evidence"):
        validate_agent_answer(
            candidate("`printf` 是C库中的格式化输出函数。"),
            [evidence("E001", "程序请求输出。"), evidence("E002", "printf 是C库函数。")],
            [],
        )


def test_supported_library_distinction_and_math_identifiers_remain_valid():
    validate_agent_answer(
        candidate("`printf` 是C库函数，不等于内核系统调用。"),
        [evidence("E001", "printf 是C库函数，可能借助系统调用完成输出。")],
        [],
    )
    validate_agent_answer(
        candidate("按 `Need = Max - Allocation` 逐项计算。"),
        [evidence("E001", "Need=Max−Allocation")],
        [],
    )


def test_general_example_is_allowed_only_as_separate_supplement_without_course_citation():
    validate_agent_answer(
        candidate(
            "通用补充：printf() 是C库函数，缓冲输出不保证每次立刻进入内核。", "supplement", ()
        ),
        [],
        [],
    )


@pytest.mark.parametrize(
    "context",
    [
        {"school_topic": "problem:banker"},
        {"school_question_id": "synthetic-school-question"},
        {"exam_question_id": "synthetic-exam-question"},
    ],
)
def test_current_concrete_question_uses_strong_route_even_for_short_followup(context):
    request = AgentAsk(page=AgentPage(course_id="synthetic", **context), message="这一步为什么？")
    assert answer_purpose(request) == "global_course_qa_complex"


def test_ordinary_concept_page_keeps_economical_route():
    request = AgentAsk(
        page=AgentPage(course_id="synthetic", school_topic="essential:os-functions"),
        message="用一个例子解释操作系统的作用。",
    )
    assert answer_purpose(request) == "global_course_qa"
