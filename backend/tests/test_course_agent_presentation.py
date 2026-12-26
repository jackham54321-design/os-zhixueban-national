"""Regression cases for harmless presentation cleanup without relaxing grounding."""

import json

import pytest

from os_agent_system.modules.qa.course_agent_contract import (
    AgentEvidence,
    prepare_agent_answer,
    validate_agent_answer,
)


def answer() -> dict:
    return {
        "schema_version": "course-agent-v1",
        "paragraphs": [{"kind": "course", "text": "共享资源需要协调。", "evidence_ids": ["E001"]}],
        "resource_ids": [],
        "suggestions": [],
    }


def sources() -> list[AgentEvidence]:
    return [
        AgentEvidence(
            id="E001",
            label="资料",
            text="共享资源需要协调。",
            source="合成课程",
            url="/learn/test",
            version="test",
        )
    ]


def prepare(data):
    return prepare_agent_answer(json.dumps(data, ensure_ascii=False), sources(), [])


def test_already_valid_answer_is_unchanged():
    data = answer()
    actual, repairs = prepare(data)
    assert repairs == ()
    assert actual == validate_agent_answer(json.dumps(data), sources(), [])


def test_unknown_internal_reference_type_is_not_accepted():
    data = answer()
    data["paragraphs"] = [{"kind": "reference_clarification", "text": "需要确认所指。",
                           "evidence_ids": []}]
    with pytest.raises(ValueError):
        prepare(data)


@pytest.mark.parametrize("empty", ["", "  \n\t"])
def test_empty_uncited_clarification_does_not_discard_a_good_answer(empty):
    data = answer()
    data["paragraphs"].append({"kind": "clarification", "text": empty, "evidence_ids": []})
    with pytest.raises(ValueError):
        validate_agent_answer(json.dumps(data), sources(), [])
    actual, repairs = prepare(data)
    assert actual.model_dump() == answer()
    assert repairs == ("empty_clarification_removed",)


def test_optional_suggestions_are_capped_after_all_items_are_checked():
    data = answer()
    data["suggestions"] = ["第一问", "第二问", "第三问", "第四问"]
    actual, repairs = prepare(data)
    assert actual.suggestions == data["suggestions"][:3]
    assert repairs == ("suggestions_limited_to_three",)
    for invalid in ("", " ", "x" * 151, 1, {"text": "hidden"}):
        data["suggestions"][-1] = invalid
        with pytest.raises(ValueError):
            prepare(data)


@pytest.mark.parametrize(
    "part",
    [
        {"kind": "course", "text": "", "evidence_ids": ["E001"]},
        {"kind": "supplement", "text": "", "evidence_ids": []},
        {"kind": "clarification", "text": "", "evidence_ids": ["E999"]},
        {"kind": "clarification", "text": "", "evidence_ids": [], "hidden": "payload"},
        {"kind": "clarification", "text": " " * 4001, "evidence_ids": []},
    ],
)
def test_non_optional_or_malformed_empty_content_is_not_silently_dropped(part):
    data = answer()
    data["paragraphs"].append(part)
    with pytest.raises(ValueError):
        prepare(data)


def test_empty_answer_or_too_many_paragraphs_still_fails():
    data = answer()
    empty = {"kind": "clarification", "text": "", "evidence_ids": []}
    data["paragraphs"] = [empty]
    with pytest.raises(ValueError):
        prepare(data)
    data["paragraphs"] = answer()["paragraphs"] + [empty] * 8
    with pytest.raises(ValueError):
        prepare(data)


@pytest.mark.parametrize("defect", ["evidence", "resource", "code", "extra", "kind"])
def test_presentation_cleanup_never_bypasses_other_rejections(defect):
    data = answer()
    data["paragraphs"].append({"kind": "clarification", "text": "", "evidence_ids": []})
    data["suggestions"] = ["a", "b", "c", "d"]
    if defect == "evidence":
        data["paragraphs"][0]["evidence_ids"] = ["E999"]
    elif defect == "resource":
        data["resource_ids"] = ["L999"]
    elif defect == "code":
        data["paragraphs"][0]["text"] = "printf()保证每次写入。"
    elif defect == "extra":
        data["unexpected"] = "field"
    else:
        data["paragraphs"][0]["kind"] = "supplement"
    with pytest.raises(ValueError):
        prepare(data)


def test_duplicate_keys_are_rejected_when_a_repair_would_be_needed():
    text = json.dumps(answer()).replace(
        '"suggestions": []', '"suggestions": [], "suggestions": ["a","b","c","d"]'
    )
    with pytest.raises(ValueError, match="duplicate_answer_field"):
        prepare_agent_answer(text, sources(), [])


@pytest.mark.parametrize("text", ["not json", "null", "[]"])
def test_malformed_top_level_never_becomes_an_answer(text):
    with pytest.raises(ValueError):
        prepare_agent_answer(text, sources(), [])
