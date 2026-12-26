from __future__ import annotations

import json
from pathlib import Path

import pytest
from openpyxl import load_workbook

from os_agent_system.modules.content.validator import (
    _formative_checkpoint_findings,
    validate_content_package,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CURRICULUM = PROJECT_ROOT / "scripts/beginner_full_path/data/curriculum.json"
PACKAGE_ROOT = PROJECT_ROOT / "outputs/20260831-beginner-full-path-original"
WORKBOOK = PACKAGE_ROOT / "操作系统课程智能体_初学者原创全路径候选.xlsx"
ASSETS = PACKAGE_ROOT / "assets"


def test_beginner_full_path_package_exposes_the_frozen_manifest() -> None:
    payload = json.loads(CURRICULUM.read_text(encoding="utf-8"))

    assert payload["schema_version"] == "beginner-full-path-curriculum-v1"
    assert set(payload) == {
        "schema_version",
        "counts",
        "chapters",
        "stages",
        "lessons",
        "pilot_lesson_ids",
        "high_density_question_anchor_ids",
    }


def test_beginner_full_path_candidate_is_runtime_ready() -> None:
    report = validate_content_package(WORKBOOK, ASSETS)

    assert report.status == "ready"
    assert report.gates == {
        "source_integrity": "passed",
        "teacher_parameters": "passed",
        "runtime_grading": "passed",
        "retest_pool": "passed",
    }
    assert report.findings == []
    assert report.metrics["workbook_sheet_count"] == 20
    assert report.metrics["sheet_counts"]["教学内容块"] == 698
    assert report.metrics["sheet_counts"]["学习阶段"] == 21
    assert report.metrics["sheet_counts"]["阶段测试蓝图"] == 21
    assert report.metrics["adaptive_retest_blueprint_count"] == 21
    assert report.metrics["runtime_retest_pool_blocker_count"] == 0
    assert report.metrics["content_package_kind"] == "beginner_full_path"
    assert report.metrics["beginner_full_path_review_anchor_count"] == 13


def test_formative_checkpoint_rejects_an_answer_key_outside_its_options(
    tmp_path: Path,
) -> None:
    mutated = tmp_path / "invalid-formative-key.xlsx"
    workbook = load_workbook(WORKBOOK, read_only=False, data_only=False)
    worksheet = workbook["教学内容块"]
    headers = {str(cell.value): cell.column for cell in worksheet[1] if cell.value}
    target_row = next(
        row
        for row in range(2, worksheet.max_row + 1)
        if worksheet.cell(row, headers["内容块ID"]).value == "BEGIN-FULL-BLK-001-08"
    )
    payload = json.loads(worksheet.cell(target_row, headers["结构化载荷"]).value)
    payload["assessment_mode"] = "formative_not_graded"
    payload["answer_key"] = "Z"
    worksheet.cell(target_row, headers["结构化载荷"]).value = json.dumps(
        payload, ensure_ascii=False
    )
    workbook.save(mutated)

    report = validate_content_package(mutated, ASSETS)

    assert report.status == "blocked"
    assert "formative_checkpoint_answer_key_invalid" in {
        finding.code for finding in report.findings
    }


def test_formative_checkpoint_check_supports_packages_without_teaching_blocks() -> None:
    assert _formative_checkpoint_findings({}) == []


def test_formative_checkpoint_check_rejects_invalid_key_when_blocks_exist() -> None:
    findings = _formative_checkpoint_findings({
        "教学内容块": [{
            "_row": 2,
            "内容块ID": "synthetic-checkpoint",
            "结构化载荷": json.dumps({
                "kind": "checkpoint",
                "assessment_mode": "formative_not_graded",
                "prompt": "选择",
                "options": {"A": "甲"},
                "answer_key": "Z",
            }),
        }],
    })
    assert [finding.code for finding in findings] == [
        "formative_checkpoint_answer_key_invalid"
    ]


def test_formative_reflection_without_options_does_not_require_an_answer_key() -> None:
    assert _formative_checkpoint_findings({
        "教学内容块": [{
            "_row": 2,
            "内容块ID": "synthetic-reflection",
            "结构化载荷": json.dumps({
                "kind": "checkpoint",
                "assessment_mode": "formative_not_graded",
                "prompt": "反思",
                "options": {},
            }),
        }],
    }) == []


@pytest.mark.parametrize(
    ("options", "answer_key"),
    [(["甲", "乙"], "A"), ({"A": "甲", "B": "乙"}, "B")],
)
def test_formative_checkpoint_accepts_list_and_dict_option_keys(
    tmp_path: Path, options: object, answer_key: str
) -> None:
    mutated = tmp_path / f"valid-formative-{answer_key}.xlsx"
    workbook = load_workbook(WORKBOOK, read_only=False, data_only=False)
    worksheet = workbook["教学内容块"]
    headers = {str(cell.value): cell.column for cell in worksheet[1] if cell.value}
    target_row = next(
        row
        for row in range(2, worksheet.max_row + 1)
        if worksheet.cell(row, headers["内容块ID"]).value == "BEGIN-FULL-BLK-001-08"
    )
    payload = json.loads(worksheet.cell(target_row, headers["结构化载荷"]).value)
    payload.update(
        assessment_mode="formative_not_graded", options=options, answer_key=answer_key
    )
    worksheet.cell(target_row, headers["结构化载荷"]).value = json.dumps(
        payload, ensure_ascii=False
    )
    workbook.save(mutated)

    report = validate_content_package(mutated, ASSETS)

    assert report.status == "ready"


@pytest.mark.parametrize(
    ("review_anchor_id", "expected_code"),
    [
        ("KP-99-999", "beginner_full_path_review_anchor_unknown"),
        ("KP-08-020", "beginner_full_path_review_anchor_not_earlier"),
    ],
)
def test_beginner_review_anchors_fail_closed(
    tmp_path: Path,
    review_anchor_id: str,
    expected_code: str,
) -> None:
    mutated = tmp_path / "mutated.xlsx"
    workbook = load_workbook(WORKBOOK, read_only=False, data_only=False)
    worksheet = workbook["阶段测试蓝图"]
    headers = {
        str(cell.value): cell.column for cell in worksheet[1] if cell.value is not None
    }
    stage_column = headers["阶段ID"]
    coverage_column = headers["知识点覆盖"]
    target_row = next(
        row
        for row in range(2, worksheet.max_row + 1)
        if worksheet.cell(row, stage_column).value == "STG-01-3"
    )
    worksheet.cell(target_row, coverage_column).value = (
        f"当前阶段 1 个知识点\uff1b必要复习 {review_anchor_id}。"
    )
    workbook.save(mutated)

    report = validate_content_package(mutated, ASSETS)
    assert report.status == "blocked"
    assert expected_code in {finding.code for finding in report.findings}
