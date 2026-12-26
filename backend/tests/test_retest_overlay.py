from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

SYSTEM_ROOT = Path(__file__).resolve().parents[2]
KG_ROOT = SYSTEM_ROOT.parent
OVERLAY = SYSTEM_ROOT / "content-overlays" / "v1.8-retest-candidates.json"
WORKBOOK = (
    KG_ROOT
    / "outputs"
    / "20260715-os-agent-data-cleaning"
    / "操作系统课程智能体_清洗数据_v1.8.xlsx"
)


def _ids_from_sheet(sheet_name: str, column_name: str) -> set[str]:
    workbook = load_workbook(WORKBOOK, read_only=True, data_only=True)
    rows = workbook[sheet_name].iter_rows(values_only=True)
    headers = list(next(rows))
    index = headers.index(column_name)
    return {str(row[index]) for row in rows if row[index] is not None}


def test_retest_overlay_is_non_colliding_and_teacher_gated() -> None:
    payload: dict[str, Any] = json.loads(OVERLAY.read_text(encoding="utf-8"))
    questions = payload["questions"]
    question_ids = [item["question_id"] for item in questions]

    assert payload["base_content"] == "操作系统课程智能体_清洗数据_v1.8"
    assert payload["status"] == "awaiting_teacher_review"
    assert payload["intent"] == "future_optional_pool_expansion_not_merged_into_v1.8"
    assert [
        (item["stage_id"], item["original_available"], item["candidate_available_after_approval"])
        for item in payload["pool_effect"]
    ] == [
        ("STG-04-1", 7, 11),
        ("STG-07-3", 8, 12),
    ]
    assert len(questions) == len(set(question_ids)) == 8
    assert not set(question_ids) & _ids_from_sheet("题库", "题目ID")
    assert all(item["review_status"] == "待教师审核" for item in questions)
    assert all(item["default_pool_eligible"] is False for item in questions)

    coverage = Counter(
        knowledge_point_id
        for question in questions
        for knowledge_point_id in question["knowledge_point_ids"]
    )
    assert coverage == {
        "KP-04-001": 2,
        "KP-04-008": 2,
        "KP-07-025": 2,
        "KP-07-033": 2,
    }
    assert set(coverage) <= _ids_from_sheet("知识点", "知识点ID")
    assert {question["stage_id"] for question in questions} <= _ids_from_sheet(
        "学习阶段", "阶段ID"
    )

    for question in questions:
        options = question.get("options")
        if options:
            assert question["standard_answer"] in options
