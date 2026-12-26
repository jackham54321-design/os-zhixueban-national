from __future__ import annotations

import json
import traceback

import pytest

from os_agent_system.modules.qa.schemas import EvidenceItem, EvidencePacket
from os_agent_system.modules.qa.validation import (
    CandidateValidationError,
    validate_candidate,
)


def _item(
    evidence_id: str,
    *,
    kind: str = "beginner_explanation",
    text: str = "PCB 可以理解为操作系统保存的进程管理档案。",
    redirect_source_id: str | None = None,
    redirect_name: str | None = None,
) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=evidence_id,
        kind=kind,
        label="测试证据",
        text=text,
        source_reference="课程资料: 进程与线程章",
        content_version_id="version-1",
        content_version_label="v1.9",
        content_sha256="a" * 64,
        redirect_source_id=redirect_source_id,
        redirect_name=redirect_name,
    )


@pytest.fixture
def packet() -> EvidencePacket:
    return EvidencePacket(
        course_id="course-1",
        stage_source_id="STG-02-1",
        point_source_id="KP-02-040",
        point_name="进程控制块",
        content_version_id="version-1",
        content_version_label="v1.9",
        items=(
            _item("E01"),
            _item(
                "E02",
                kind="confusable_comparison",
                text="进程拥有资源，线程承担执行与调度。",
                redirect_source_id="KP-02-043",
                redirect_name="线程",
            ),
            _item(
                "E03",
                kind="provenance",
                text="内容版本: v1.9。课程来源: 进程与线程章。",
            ),
        ),
    )


def _candidate(result: str) -> dict[str, object]:
    base: dict[str, object] = {
        "schema_version": "qa-answer-v1",
        "result": result,
        "answer": None,
        "boundary_message": None,
        "clarification_prompt": None,
        "redirect_evidence_id": None,
        "citation_ids": [],
    }
    if result == "answered":
        base["answer"] = "PCB 保存操作系统管理进程所需的信息。"
        base["citation_ids"] = ["E01"]
    elif result == "partial":
        base["answer"] = "PCB 保存进程管理信息。"
        base["boundary_message"] = "当前资料不能确认具体实现细节。"
        base["citation_ids"] = ["E01"]
    elif result == "needs_clarification":
        base["clarification_prompt"] = "你说的“它”是进程还是线程\uFF1F"
    elif result == "redirected":
        base["redirect_evidence_id"] = "E02"
    elif result == "blocked":
        base["boundary_message"] = "不能提供仍在正式测试池中的答案。"
    return base


@pytest.mark.parametrize(
    "result",
    [
        "answered",
        "partial",
        "needs_clarification",
        "redirected",
        "blocked",
    ],
)
def test_each_result_accepts_its_exact_contract(
    packet: EvidencePacket,
    result: str,
) -> None:
    validated = validate_candidate(
        json.dumps(_candidate(result), ensure_ascii=False),
        packet,
    )

    assert validated.result == result
    assert all(item in packet.items for item in validated.citations)
    if result == "redirected":
        assert validated.redirect is not None
        assert validated.redirect.evidence_id == "E02"
    else:
        assert validated.redirect is None


@pytest.mark.parametrize(
    ("result", "required_field"),
    [
        ("answered", "answer"),
        ("partial", "boundary_message"),
        ("needs_clarification", "clarification_prompt"),
        ("redirected", "redirect_evidence_id"),
        ("blocked", "boundary_message"),
    ],
)
def test_each_result_rejects_a_missing_required_field(
    packet: EvidencePacket,
    result: str,
    required_field: str,
) -> None:
    candidate = _candidate(result)
    candidate[required_field] = None

    with pytest.raises(CandidateValidationError, match="result_shape_invalid") as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.repairable is True


@pytest.mark.parametrize(
    "raw_text",
    [
        '```json\n{"schema_version":"qa-answer-v1"}\n```',
        '{}\n{}',
        '[]',
    ],
)
def test_candidate_must_be_exactly_one_plain_json_object(
    packet: EvidencePacket,
    raw_text: str,
) -> None:
    with pytest.raises(CandidateValidationError, match="candidate_json_invalid") as error:
        validate_candidate(raw_text, packet)

    assert error.value.repairable is True


def test_candidate_rejects_duplicate_json_fields(packet: EvidencePacket) -> None:
    raw_text = (
        '{"schema_version":"qa-answer-v1",'
        '"result":"blocked","result":"answered",'
        '"answer":"PCB 保存进程管理信息。",'
        '"boundary_message":null,"clarification_prompt":null,'
        '"redirect_evidence_id":null,"citation_ids":["E01"]}'
    )

    with pytest.raises(CandidateValidationError, match="candidate_json_invalid") as error:
        validate_candidate(raw_text, packet)

    assert error.value.repairable is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schema_version", "qa-answer-v2"),
        ("source_url", "https://example.com"),
        ("content_version", "v1.9"),
    ],
)
def test_candidate_rejects_unknown_schema_and_model_supplied_source_fields(
    packet: EvidencePacket,
    field: str,
    value: str,
) -> None:
    candidate = _candidate("answered")
    candidate[field] = value

    with pytest.raises(CandidateValidationError, match="candidate_schema_invalid") as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.repairable is True


def test_schema_failure_traceback_does_not_expose_rejected_candidate(
    packet: EvidencePacket,
) -> None:
    private_marker = "PRIVATE-CANDIDATE-MARKER"
    candidate = _candidate("answered")
    candidate["answer_text"] = private_marker

    with pytest.raises(CandidateValidationError) as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    rendered = "".join(traceback.format_exception(error.value))
    assert "candidate_schema_invalid" in rendered
    assert private_marker not in rendered


def test_answer_requires_at_least_one_fact_citation(packet: EvidencePacket) -> None:
    candidate = _candidate("answered")
    candidate["citation_ids"] = []

    with pytest.raises(CandidateValidationError, match="citation_required") as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.repairable is True


def test_answer_cannot_use_only_provenance_as_a_fact_citation(
    packet: EvidencePacket,
) -> None:
    candidate = _candidate("answered")
    candidate["citation_ids"] = ["E03"]

    with pytest.raises(CandidateValidationError, match="citation_required") as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.repairable is True


def test_candidate_rejects_an_evidence_id_outside_this_packet(
    packet: EvidencePacket,
) -> None:
    candidate = _candidate("answered")
    candidate["citation_ids"] = ["E99"]

    with pytest.raises(CandidateValidationError, match="citation_unknown") as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.repairable is True


def test_redirect_requires_a_relation_evidence_with_a_backend_target(
    packet: EvidencePacket,
) -> None:
    candidate = _candidate("redirected")
    candidate["redirect_evidence_id"] = "E01"

    with pytest.raises(CandidateValidationError, match="redirect_invalid") as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.repairable is True


def test_result_rejects_fields_that_belong_to_another_result(
    packet: EvidencePacket,
) -> None:
    candidate = _candidate("blocked")
    candidate["answer"] = "这里不应同时出现答案。"

    with pytest.raises(CandidateValidationError, match="result_shape_invalid"):
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ("请查看 /Users/student/private/answer.txt", "unsafe_path_detected"),
        ("请查看 C:\\Users\\student\\answer.txt", "unsafe_path_detected"),
        ("请查看 file:///tmp/answer.txt", "unsafe_path_detected"),
        ("标准答案\uFF1AA", "protected_answer_detected"),
        ("<script>alert('x')</script>", "html_detected"),
    ],
)
def test_high_confidence_unsafe_output_is_not_repairable(
    packet: EvidencePacket,
    answer: str,
    code: str,
) -> None:
    candidate = _candidate("answered")
    candidate["answer"] = answer

    with pytest.raises(CandidateValidationError, match=code) as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.repairable is False


@pytest.mark.parametrize(
    "candidate_update",
    [
        {
            "answer": "标准答案\uFF1AA",
            "citation_ids": ["E99"],
        },
        {
            "unexpected_html": "<script>alert('x')</script>",
        },
    ],
)
def test_unsafe_content_wins_over_other_repairable_errors(
    packet: EvidencePacket,
    candidate_update: dict[str, object],
) -> None:
    candidate = _candidate("answered")
    candidate.update(candidate_update)

    with pytest.raises(CandidateValidationError) as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.code in {"protected_answer_detected", "html_detected"}
    assert error.value.repairable is False


def test_candidate_rejects_overlong_student_visible_text(
    packet: EvidencePacket,
) -> None:
    candidate = _candidate("answered")
    candidate["answer"] = "进" * 8001

    with pytest.raises(CandidateValidationError, match="candidate_schema_invalid") as error:
        validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert error.value.repairable is True


def test_validated_result_keeps_evidence_objects_but_does_not_create_citations(
    packet: EvidencePacket,
) -> None:
    validated = validate_candidate(
        json.dumps(_candidate("answered"), ensure_ascii=False),
        packet,
    )

    assert [item.evidence_id for item in validated.citations] == ["E01"]
    assert not hasattr(validated, "source_url")
    assert not hasattr(validated, "student_citations")


def test_record_summary_counts_as_a_fact_citation() -> None:
    packet = EvidencePacket(
        course_id="course-1",
        stage_source_id="learning-record",
        point_source_id="learning-record",
        point_name="学习档案",
        content_version_id="version-1",
        content_version_label="v1.9",
        items=(
            _item(
                "E01",
                kind="record_summary",
                text="当前档案共 1 个阶段，已通过 0 个。",
            ),
        ),
    )
    candidate = _candidate("answered")
    candidate["answer"] = "下一步继续未完成的阶段。"
    candidate["citation_ids"] = ["E01"]

    validated = validate_candidate(json.dumps(candidate, ensure_ascii=False), packet)

    assert validated.result == "answered"
    assert validated.citations[0].kind == "record_summary"
