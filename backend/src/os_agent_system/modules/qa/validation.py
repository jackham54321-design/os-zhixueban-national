from __future__ import annotations

import json
import re
from typing import Never

from pydantic import ValidationError

from os_agent_system.modules.qa.evidence import (
    FILE_URI_PATTERN,
    UNIX_PATH_PATTERN,
    WINDOWS_PATH_PATTERN,
)
from os_agent_system.modules.qa.schemas import (
    EvidenceItem,
    EvidencePacket,
    QaCandidate,
    ValidatedQaResult,
)

HTML_PATTERN = re.compile(r"<[A-Za-z][^>]*>")
PROTECTED_ANSWER_PATTERN = re.compile(
    r"(?:^|\n)\s*(?:标准答案|正确答案|参考答案|答案解析)\s*[:\uFF1A]"
)
FACT_EVIDENCE_KINDS = frozenset(
    {
        "identity",
        "learning_objective",
        "mastery_requirement",
        "teaching_scope",
        "beginner_explanation",
        "reinforcement_explanation",
        "required_predecessor",
        "recommended_predecessor",
        "confusable_comparison",
        "source_excerpt",
        "record_summary",
        "record_stage",
        "record_next_task",
        "record_due_review",
        "record_wrong_book_count",
    }
)
MAX_RAW_CANDIDATE_LENGTH = 20_000


class CandidateValidationError(ValueError):
    """Safe validation failure that never contains provider output."""

    def __init__(self, code: str, *, repairable: bool) -> None:
        self.code = code
        self.repairable = repairable
        super().__init__(code)


def _fail(code: str, *, repairable: bool = True) -> Never:
    raise CandidateValidationError(code, repairable=repairable) from None


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _validate_result_shape(candidate: QaCandidate) -> None:
    answer = _clean(candidate.answer)
    boundary = _clean(candidate.boundary_message)
    clarification = _clean(candidate.clarification_prompt)
    redirect = _clean(candidate.redirect_evidence_id)
    has_citations = bool(candidate.citation_ids)

    valid = False
    if candidate.result == "answered":
        valid = bool(answer) and not boundary and not clarification and not redirect
    elif candidate.result == "partial":
        valid = bool(answer and boundary) and not clarification and not redirect
    elif candidate.result == "needs_clarification":
        valid = (
            bool(clarification)
            and not answer
            and not boundary
            and not redirect
            and not has_citations
        )
    elif candidate.result == "redirected":
        valid = (
            bool(redirect)
            and not answer
            and not boundary
            and not clarification
            and not has_citations
        )
    elif candidate.result == "blocked":
        valid = (
            bool(boundary)
            and not answer
            and not clarification
            and not redirect
            and not has_citations
        )

    if not valid:
        _fail("result_shape_invalid")


def _validate_safe_text(value: str | None) -> None:
    if value is None:
        return
    if (
        FILE_URI_PATTERN.search(value)
        or WINDOWS_PATH_PATTERN.search(value)
        or UNIX_PATH_PATTERN.search(value)
    ):
        _fail("unsafe_path_detected", repairable=False)
    if PROTECTED_ANSWER_PATTERN.search(value):
        _fail("protected_answer_detected", repairable=False)
    if HTML_PATTERN.search(value):
        _fail("html_detected", repairable=False)


def _validate_safe_value(value: object) -> None:
    if isinstance(value, str):
        _validate_safe_text(value)
    elif isinstance(value, dict):
        for child in value.values():
            _validate_safe_value(child)
    elif isinstance(value, list):
        for child in value:
            _validate_safe_value(child)


def _reject_duplicate_pairs(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    value: dict[str, object] = {}
    for key, child in pairs:
        if key in value:
            _fail("candidate_json_invalid")
        value[key] = child
    return value


def _parse_candidate(raw_text: str) -> QaCandidate:
    if len(raw_text) > MAX_RAW_CANDIDATE_LENGTH:
        _fail("candidate_schema_invalid")
    _validate_safe_text(raw_text)
    try:
        payload: object = json.loads(
            raw_text,
            object_pairs_hook=_reject_duplicate_pairs,
        )
    except (json.JSONDecodeError, TypeError):
        _fail("candidate_json_invalid")
    if not isinstance(payload, dict):
        _fail("candidate_json_invalid")
    _validate_safe_value(payload)
    try:
        return QaCandidate.model_validate(payload)
    except ValidationError:
        _fail("candidate_schema_invalid")


def validate_candidate(
    raw_text: str,
    packet: EvidencePacket,
) -> ValidatedQaResult:
    """Validate one model candidate without creating student-visible citations."""

    candidate = _parse_candidate(raw_text)
    _validate_result_shape(candidate)

    evidence_by_id = {item.evidence_id: item for item in packet.items}
    try:
        citations = tuple(evidence_by_id[item_id] for item_id in candidate.citation_ids)
    except KeyError:
        _fail("citation_unknown")

    if candidate.result in {"answered", "partial"} and not any(
        item.kind in FACT_EVIDENCE_KINDS for item in citations
    ):
        _fail("citation_required")

    redirect_item: EvidenceItem | None = None
    if candidate.result == "redirected":
        redirect_id = _clean(candidate.redirect_evidence_id)
        if redirect_id is None:
            _fail("redirect_invalid")
        redirect_item = evidence_by_id.get(redirect_id)
        if (
            redirect_item is None
            or redirect_item.redirect_source_id is None
            or redirect_item.redirect_name is None
        ):
            _fail("redirect_invalid")

    answer = _clean(candidate.answer)
    boundary_message = _clean(candidate.boundary_message)
    clarification_prompt = _clean(candidate.clarification_prompt)
    for value in (answer, boundary_message, clarification_prompt):
        _validate_safe_text(value)

    return ValidatedQaResult(
        result=candidate.result,
        answer=answer,
        boundary_message=boundary_message,
        clarification_prompt=clarification_prompt,
        citations=citations,
        redirect=redirect_item,
    )
