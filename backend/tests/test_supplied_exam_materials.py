from __future__ import annotations

import copy

import pytest

from os_agent_system.modules.content.exam_materials import (
    SUPPLIED_EXAM_RAW_KEY,
    SUPPLIED_EXAM_SOURCE_TYPE,
    canonical_supplied_exam_sha256,
    plain_exam_prompt,
    supplied_exam_errors,
)
from os_agent_system.modules.content.models import Question
from os_agent_system.modules.learning.navigation import _supplied_past_exam_question


def material(*, comprehensive: bool = False, disputed: bool = False) -> dict:
    blocks = [{"kind": "paragraph", "text": "用于边界测试的合成题设。"}]
    parts = (
        [
            {
                "number": 1,
                "prompt": "说明理由。",
                "reference_answer": "合成参考。",
                "checkpoints": ["给出理由"],
            }
        ]
        if comprehensive
        else []
    )
    answer = "(1) 合成参考。" if comprehensive else "" if disputed else "A"
    options = {} if comprehensive else dict.fromkeys("ABCD", "合成选项")
    metadata = {
        "schema_version": "supplied-exam-v1",
        "year": 2026,
        "number": 46 if comprehensive else 29,
        "question_type": ("comprehensive" if comprehensive else "single_choice"),
        "subject_review_status": "passed",
        "reviewed_on": "2026-10-02",
        "answer_verification_status": "disputed" if disputed else "verified",
        "answer_candidates": ["C"] if disputed else [],
        "version_note": "合成争议说明" if disputed else None,
        "capability_tags": ["合成测试"],
        "prompt_blocks": blocks,
        "subquestions": parts,
        "source_documents": [
            {
                "title": "合成资料，不是实际核验凭证",
                "role": role,
                "document_sha256": "a" * 64,
                "document_page_count": 10,
                "pages": [9],
            }
            for role in ("question", "answer")
        ],
        "original_explanation": {
            "answer_logic": "合成推导",
            "decision_rule": "合成规则",
            "option_analysis": {} if comprehensive else dict.fromkeys("ABCD", "合成分析"),
        },
    }
    prompt = plain_exam_prompt(blocks, parts)
    metadata["record_sha256"] = canonical_supplied_exam_sha256(
        prompt=prompt,
        options=options,
        standard_answer=answer,
        metadata=metadata,
    )
    return {
        "source_id": f"OS408-MM-Q-TRUE-2026-{metadata['number']}",
        "prompt": prompt,
        "options": options,
        "standard_answer": answer,
        "metadata": metadata,
    }


@pytest.mark.parametrize("mode", ["choice", "comprehensive", "disputed"])
def test_complete_supplied_record_is_valid(mode: str) -> None:
    assert (
        supplied_exam_errors(
            **material(
                comprehensive=mode == "comprehensive",
                disputed=mode == "disputed",
            )
        )
        == []
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("number", "46"),
        ("number", True),
        ("question_type", []),
        ("answer_verification_status", []),
        ("subject_review_status", "pending"),
        ("source_documents", []),
        ("prompt_blocks", []),
        ("capability_tags", []),
    ],
)
def test_malformed_supplied_records_fail_closed(field: str, value: object) -> None:
    record = material()
    record["metadata"][field] = value
    assert supplied_exam_errors(**record)


def test_altered_reference_or_missing_subpart_is_rejected() -> None:
    record = material(comprehensive=True)
    record["metadata"]["subquestions"][0]["reference_answer"] = "被修改"
    assert "supplied_exam_reference_answer_mismatch" in supplied_exam_errors(**record)
    record = material(comprehensive=True)
    record["metadata"]["subquestions"] = []
    assert "supplied_exam_subquestions_invalid" in supplied_exam_errors(**record)


def test_source_pages_and_hash_are_not_cosmetic() -> None:
    record = material()
    record["metadata"]["source_documents"][0]["pages"] = [11]
    assert "supplied_exam_document_source_invalid" in supplied_exam_errors(**record)
    record = material()
    record["metadata"]["source_documents"][0]["document_sha256"] = "b" * 64
    assert "supplied_exam_record_hash_mismatch" in supplied_exam_errors(**record)


def test_dispute_cannot_keep_a_deterministic_answer() -> None:
    record = material(disputed=True)
    record["standard_answer"] = "C"
    assert "supplied_exam_answer_status_invalid" in supplied_exam_errors(**record)
    record = material(disputed=True)
    record["metadata"]["answer_candidates"] = [[]]
    assert supplied_exam_errors(**record)


def test_2019_identity_uses_43_44_not_45_46() -> None:
    record = copy.deepcopy(material(comprehensive=True))
    record["metadata"]["year"] = 2019
    record["source_id"] = "OS408-MM-Q-TRUE-2019-46"
    assert "supplied_exam_identity_or_review_invalid" in supplied_exam_errors(**record)


@pytest.mark.parametrize("case", ["candidate_string", "analysis_list", "paragraph_headers"])
def test_correct_hash_does_not_allow_malformed_response_fields(case: str) -> None:
    record = material(comprehensive=case == "analysis_list")
    metadata = record["metadata"]
    if case == "candidate_string":
        metadata["answer_candidates"] = "A"
    elif case == "analysis_list":
        metadata["original_explanation"]["option_analysis"] = {"A": []}
    else:
        metadata["prompt_blocks"][0]["headers"] = 5
    metadata["record_sha256"] = canonical_supplied_exam_sha256(
        prompt=record["prompt"],
        options=record["options"],
        standard_answer=record["standard_answer"],
        metadata=metadata,
    )
    assert supplied_exam_errors(**record)
    question = Question(
        source_id=record["source_id"],
        source_type=SUPPLIED_EXAM_SOURCE_TYPE,
        prompt=record["prompt"],
        options=record["options"],
        standard_answer=record["standard_answer"],
        answer_status="verified",
        review_status="approved",
        raw_data={"解析原创声明": "original", SUPPLIED_EXAM_RAW_KEY: metadata},
    )
    assert _supplied_past_exam_question(question) is None


@pytest.mark.parametrize("kind", [[], {}, 7, "unknown"])
def test_recomputed_hash_cannot_crash_review_position_validation(kind: object) -> None:
    record = material(comprehensive=True)
    record["metadata"]["review_positions"] = [
        {
            "kind": kind,
            "parts": [1],
            "lesson_title": "test",
            "method": "test",
            "focus": "test",
        }
    ]
    record["metadata"]["record_sha256"] = canonical_supplied_exam_sha256(
        prompt=record["prompt"],
        options=record["options"],
        standard_answer=record["standard_answer"],
        metadata=record["metadata"],
    )
    assert "supplied_exam_review_positions_invalid" in supplied_exam_errors(**record)
    question = Question(
        source_id=record["source_id"],
        source_type=SUPPLIED_EXAM_SOURCE_TYPE,
        prompt=record["prompt"],
        options=record["options"],
        standard_answer=record["standard_answer"],
        answer_status="verified",
        review_status="approved",
        raw_data={"解析原创声明": "original", SUPPLIED_EXAM_RAW_KEY: record["metadata"]},
    )
    assert _supplied_past_exam_question(question) is None
