from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from scripts.original_408.build_full_course_workbook import _question_row

from os_agent_system.modules.content.exam_materials import (
    LOCAL_EXAM_COMPARISON_RAW_KEY,
    canonical_local_exam_comparison_sha256,
    local_exam_comparison_errors,
)
from os_agent_system.modules.content.models import Question
from os_agent_system.modules.learning.navigation import _verified_past_exam_question


def legacy_question() -> Question:
    root = Path(__file__).resolve().parents[2]
    source = json.loads(
        (root / "scripts/original_408/data/process_threads_true_exam_ledger.json").read_text()
    )["questions"][0]
    row = _question_row(
        source, chapter_title="Test chapter", lesson_title="Test lesson", public_exam=True
    )
    return Question(
        source_id=row["题目ID"],
        source_type=row["来源类型"],
        prompt=row["题干"],
        options=row["选项"],
        standard_answer=row["标准答案"],
        answer_status=row["答案状态"],
        review_status=row["审核状态"],
        raw_data=row,
    )


def comparison(question: Question) -> dict:
    original = _verified_past_exam_question(question)
    assert original is not None
    result = {
        "schema_version": "exam-local-comparison-v1",
        "source_id": question.source_id,
        "question_sha256": original.question_sha256,
        "version_note": "Synthetic local comparison fixture, not real source evidence.",
        "source_documents": [
            {
                "title": "Synthetic fixture",
                "role": role,
                "document_sha256": "a" * 64,
                "document_page_count": 5,
                "pages": [3],
            }
            for role in ("question", "answer")
        ],
    }
    result["comparison_sha256"] = canonical_local_exam_comparison_sha256(result)
    return result


def test_local_pages_supplement_instead_of_replacing_public_proof() -> None:
    question = legacy_question()
    before = _verified_past_exam_question(question)
    assert before is not None
    metadata = comparison(question)
    question.raw_data = {**question.raw_data, LOCAL_EXAM_COMPARISON_RAW_KEY: metadata}
    after = _verified_past_exam_question(question)
    assert after is not None
    assert after.provenance_kind == "public_sources"
    assert after.question_sha256 == before.question_sha256
    assert after.standard_answer == before.standard_answer
    assert after.verification_sources == before.verification_sources
    assert len(after.material_sources) == 2
    assert after.version_note == metadata["version_note"]


@pytest.mark.parametrize(
    "mutation",
    ["other_question", "other_hash", "beyond_page", "bool_page", "missing_answer", "tampered_note"],
)
def test_invalid_local_binding_rejects_only_the_affected_card(mutation: str) -> None:
    question = legacy_question()
    metadata = copy.deepcopy(comparison(question))
    if mutation == "other_question":
        metadata["source_id"] = "OS408-PT-Q-TRUE-2011-25"
    elif mutation == "other_hash":
        metadata["question_sha256"] = "b" * 64
    elif mutation == "beyond_page":
        metadata["source_documents"][0]["pages"] = [6]
    elif mutation == "bool_page":
        metadata["source_documents"][0]["pages"] = [True]
    elif mutation == "missing_answer":
        metadata["source_documents"][1]["role"] = "question"
    else:
        metadata["version_note"] = "Changed after hashing"
    if mutation != "tampered_note":
        metadata["comparison_sha256"] = canonical_local_exam_comparison_sha256(metadata)
    assert local_exam_comparison_errors(
        metadata, source_id=question.source_id, question_sha256=question.raw_data["真题内容SHA256"]
    )
    question.raw_data = {**question.raw_data, LOCAL_EXAM_COMPARISON_RAW_KEY: metadata}
    assert _verified_past_exam_question(question) is None
    assert _verified_past_exam_question(legacy_question()) is not None
