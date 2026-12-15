from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from os_agent_system.modules.qa.study_tools import StudyProblem
from os_agent_system.modules.qa.vision import Picture

AgentPath = Literal["beginner", "exam_408", "final_review"]
MemoryKind = Literal["preference", "learning_goal", "open_question", "conversation_summary"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentPage(StrictModel):
    course_id: str = Field(min_length=1, max_length=36)
    path_type: AgentPath = "beginner"
    content_version_id: str | None = Field(default=None, max_length=36)
    course_path_binding_id: str | None = Field(default=None, max_length=36)
    point_source_id: str | None = Field(default=None, max_length=64)
    stage_source_id: str | None = Field(default=None, max_length=64)
    school_topic: str | None = Field(default=None, max_length=100)
    school_question_id: str | None = Field(default=None, max_length=100)
    school_practice_mode: Literal["scope", "independent", "variant"] = "scope"
    exam_question_id: str | None = Field(default=None, max_length=100)
    formal_assessment: bool = False


class AgentAsk(StrictModel):
    page: AgentPage
    conversation_id: str | None = Field(default=None, max_length=36)
    message: str = Field(min_length=1, max_length=2000)
    explanation: Literal["hint", "full"] = "hint"
    use_my_answer: bool = False
    shared_answer: str | None = Field(default=None, max_length=20000)
    history_attempt_ids: list[str] = Field(default_factory=list, max_length=3)
    tool_problem: StudyProblem | None = Field(default=None, exclude_if=lambda value: value is None)
    interpret_only: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)
    prepare_problem: bool = Field(default=False, strict=True, exclude_if=lambda value: not value)

    @model_validator(mode="after")
    def check_shared_answer_consent(self) -> AgentAsk:
        if self.interpret_only and (self.use_my_answer or self.prepare_problem or self.tool_problem
            or self.page.exam_question_id or self.page.school_question_id
            or self.page.formal_assessment
            or self.explanation!="hint" or len(self.message)>600):
            raise ValueError("standalone_interpretation_required")
        if not self.message.strip():
            raise ValueError("message_empty")
        if not self.use_my_answer and (self.shared_answer or self.history_attempt_ids):
            raise ValueError("answer_sharing_not_enabled")
        if self.prepare_problem and self.tool_problem is not None:
            raise ValueError("prepare_and_confirm_are_separate_steps")
        return self


class ImageAsk(AgentAsk):
    scan_steps: bool = Field(default=False, strict=True, exclude_if=lambda v: not v)

    def confirmation_digest(self) -> str:
        return self.picture.digest(("scan-steps-v1:" if self.scan_steps else "") + self.message)

    picture: Picture = Field(exclude=True, repr=False)
    image_consent: Literal["bailian-image-once-v1"]

    @model_validator(mode="after")
    def standalone(self) -> ImageAsk:
        if (
            self.conversation_id is not None or self.use_my_answer or self.shared_answer is not None
            or self.history_attempt_ids or self.tool_problem or self.prepare_problem
            or self.interpret_only
        ):
            raise ValueError("standalone_image_required")
        return self


class AgentEvidence(StrictModel):
    id: str
    label: str
    text: str
    source: str
    url: str
    version: str


class AgentResource(StrictModel):
    id: str
    title: str
    url: str
    kind: Literal["lesson", "image", "interactive", "question"]


class AgentParagraph(StrictModel):
    kind: Literal["course", "supplement", "clarification"]
    text: str = Field(min_length=1, max_length=4000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=8)


class AgentCandidate(StrictModel):
    schema_version: Literal["course-agent-v1"]
    paragraphs: list[AgentParagraph] = Field(min_length=1, max_length=8)
    resource_ids: list[str] = Field(default_factory=list, max_length=5)
    suggestions: list[str] = Field(default_factory=list, max_length=3)
    problem_suggestion: StudyProblem | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class MemorySuggestion(StrictModel):
    kind: MemoryKind
    text: str = Field(min_length=1, max_length=240)


class MemoryCandidate(StrictModel):
    schema_version: Literal["course-agent-memory-v1"]
    memories: list[MemorySuggestion] = Field(default_factory=list, max_length=4)


class MemoryEdit(StrictModel):
    text: str = Field(min_length=1, max_length=240)


_COMPLEX = re.compile(
    r"推导|证明|计算(?!机)|安全序列|试分配|逐步|逐次|解题|完整(解析|过程|解答)|"
    r"哪里(错|有问题)|分析.*(错|原因)|比较.*(方案|算法)|地址转换|综合题|"
    r"缺页(率|次数|几次|多少次)|换出(哪|谁)|物理地址(是|为|多少)|"
    r"(时间片|到达时刻|访问串|页框|磁道|KiB|页长|FIFO|LRU|OPT).{0,96}\d|"
    r"\d.{0,96}(几个页框|页框|缺页|换出|调度|下一站|磁道|物理地址)|"
    r"\d\s*([+*/=]|<=|>=|≤|≥)\s*\d", re.IGNORECASE
)


def answer_purpose(request: AgentAsk) -> str:
    if isinstance(request, ImageAsk):
        return "global_course_qa"
    concrete_question = bool(
        request.page.exam_question_id
        or request.page.school_question_id
        or (request.page.school_topic or "").startswith("problem:")
    )
    if (
        concrete_question
        or request.interpret_only
        or len(re.findall(r"[^?\uff1f]{5,}[?\uff1f]+", request.message)) >= 2
        or request.message.startswith("我想问的是「")
        or request.tool_problem is not None
        or request.prepare_problem
        or request.explanation == "full"
        or request.use_my_answer
        or _COMPLEX.search(request.message)
    ):
        return "global_course_qa_complex"
    return "global_course_qa"


def validate_agent_answer(
    text: str,
    evidence: list[AgentEvidence],
    resources: list[AgentResource],
) -> AgentCandidate:
    candidate = AgentCandidate.model_validate_json(text)
    evidence_ids = {item.id for item in evidence}
    evidence_text = {item.id: item.text for item in evidence}
    resource_ids = {item.id for item in resources}
    for part in candidate.paragraphs:
        if not part.text.strip():
            raise ValueError("empty_answer_paragraph")
        if not set(part.evidence_ids) <= evidence_ids:
            raise ValueError("unknown_evidence")
        if part.kind == "course" and not part.evidence_ids:
            raise ValueError("course_statement_without_evidence")
        if part.kind == "course":
            # A named code example needs support from this paragraph's citations.
            # This catches invented API details; it is not a general entailment proof.
            cited = "\n".join(evidence_text[eid] for eid in part.evidence_ids)
            allowed_names = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", cited.casefold()))
            named = set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", part.text.casefold()))
            for snippet in re.findall(r"`([^`\n]+)`", part.text):
                named.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", snippet.casefold()))
            if not named <= allowed_names:
                raise ValueError("course_code_reference_without_evidence")
        if part.kind != "course" and part.evidence_ids:
            raise ValueError("supplement_cannot_impersonate_course_source")
    if not set(candidate.resource_ids) <= resource_ids:
        raise ValueError("unknown_resource")
    if any(not s.strip() or len(s) > 150 for s in candidate.suggestions):
        raise ValueError("invalid_followup")
    return candidate


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_answer_field")
        result[key] = value
    return result


def prepare_agent_answer(
    text: str,
    evidence: list[AgentEvidence],
    resources: list[AgentResource],
) -> tuple[AgentCandidate, tuple[str, ...]]:
    """Tidy only empty optional UI content, then run the unchanged strict validator."""
    try:
        return validate_agent_answer(text, evidence, resources), ()
    except ValueError as original:
        data = json.loads(text, object_pairs_hook=_unique_json_fields)
        if not isinstance(data, dict):
            raise original
        repairs = []
        paragraphs = data.get("paragraphs")
        if isinstance(paragraphs, list) and 1 <= len(paragraphs) <= 8:
            kept = [
                part
                for part in paragraphs
                if not (
                    isinstance(part, dict)
                    and set(part) <= {"kind", "text", "evidence_ids"}
                    and part.get("kind") == "clarification"
                    and isinstance(part.get("text"), str)
                    and len(part["text"]) <= 4000
                    and not part["text"].strip()
                    and part.get("evidence_ids", []) == []
                )
            ]
            if len(kept) != len(paragraphs):
                data["paragraphs"] = kept
                repairs.append("empty_clarification_removed")
        suggestions = data.get("suggestions")
        if (
            isinstance(suggestions, list)
            and len(suggestions) > 3
            and all(
                isinstance(item, str) and item.strip() and len(item) <= 150
                for item in suggestions
            )
        ):
            data["suggestions"] = suggestions[:3]
            repairs.append("suggestions_limited_to_three")
        if not repairs:
            raise original
        candidate = validate_agent_answer(json.dumps(data, ensure_ascii=False), evidence, resources)
        return candidate, tuple(repairs)


def prepare_optional_problem_answer(
    text: str,
    evidence: list[AgentEvidence],
    resources: list[AgentResource],
) -> tuple[AgentCandidate, tuple[str, ...]]:
    """Keep a malformed optional problem from discarding a valid direct answer."""
    try:
        data = json.loads(text, object_pairs_hook=_unique_json_fields)
    except RecursionError as error:
        raise ValueError("answer_nested_too_deep") from error
    if not isinstance(data, dict):
        raise ValueError("answer_not_object")
    repairs: tuple[str, ...] = ()
    if data.get("problem_suggestion") is not None:
        try:
            TypeAdapter(StudyProblem).validate_python(data["problem_suggestion"])
        except ValueError:
            data.pop("problem_suggestion")
            repairs = ("invalid_optional_problem_omitted",)
    candidate, existing_repairs = prepare_agent_answer(
        json.dumps(data, ensure_ascii=False), evidence, resources
    )
    return candidate, (*repairs, *existing_repairs)
