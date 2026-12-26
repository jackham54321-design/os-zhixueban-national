from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

QaResultType = Literal[
    "answered",
    "partial",
    "needs_clarification",
    "redirected",
    "blocked",
]
QaConversationResultType = Literal[
    "answered",
    "partial",
    "needs_clarification",
]


@dataclass(frozen=True)
class QaPreviousTurn:
    client_request_id: str
    question: str


@dataclass(frozen=True)
class QaConversationTurn:
    question: str
    result: QaConversationResultType
    assistant_message: str

    def prompt_payload(self) -> dict[str, str]:
        return {
            "student_question": self.question,
            "assistant_result": self.result,
            "assistant_message": self.assistant_message,
        }


@dataclass(frozen=True)
class QaCommand:
    user_id: str
    access_token_id: str
    client_request_id: str
    course_id: str
    content_version_id: str
    stage_source_id: str
    point_source_id: str
    question: str
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner"
    previous_turns: tuple[QaPreviousTurn, ...] = ()
    course_path_binding_id: str | None = None


class QaCitationRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    label: str
    source_reference: str
    content_version_label: str


class QaRedirectTargetRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    url: str


class QaAnswerRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    result: QaResultType
    answer: str | None
    boundary_message: str | None
    clarification_prompt: str | None
    redirect_target: QaRedirectTargetRead | None
    citations: list[QaCitationRead]
    content_version_id: str


class QaMemoryItemRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    interaction_id: str
    client_request_id: str
    knowledge_point_source_id: str | None
    knowledge_point_title: str | None
    chapter: str | None = None
    result: str | None
    created_at: datetime
    assistant_preview: str | None


class QaMemoryListRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_version_id: str
    items: list[QaMemoryItemRead]
    next_offset: int | None = None


class QaPreviousTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: str
    question: str


class QaAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=36)
    content_version_id: str = Field(min_length=1, max_length=36)
    course_path_binding_id: str | None = Field(default=None, max_length=36)
    stage_source_id: str = Field(min_length=1, max_length=64)
    path_type: Literal["beginner", "final_review", "exam_408"] = "beginner"
    question: str
    previous_turns: list[QaPreviousTurnRequest] = Field(default_factory=list)


class QaAskRecordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str = Field(min_length=1, max_length=36)
    question: str


@dataclass(frozen=True)
class RecordQaCommand:
    user_id: str
    access_token_id: str
    client_request_id: str
    course_id: str
    question: str


class QaCandidate(BaseModel):
    """Untrusted model output before business validation."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["qa-answer-v1"]
    result: QaResultType
    answer: str | None = Field(default=None, max_length=8000)
    boundary_message: str | None = Field(default=None, max_length=2000)
    clarification_prompt: str | None = Field(default=None, max_length=1000)
    redirect_evidence_id: str | None = Field(default=None, max_length=16)
    citation_ids: list[str] = Field(default_factory=list, max_length=20)


@dataclass(frozen=True)
class EvidenceItem:
    evidence_id: str
    kind: str
    label: str
    text: str
    source_reference: str
    content_version_id: str
    content_version_label: str
    content_sha256: str
    redirect_source_id: str | None = None
    redirect_name: str | None = None
    redirect_stage_source_id: str | None = None
    relation_source_id: str | None = None


@dataclass(frozen=True)
class EvidencePacket:
    course_id: str
    stage_source_id: str
    point_source_id: str
    point_name: str
    content_version_id: str
    content_version_label: str
    items: tuple[EvidenceItem, ...]

    def prompt_payload(self) -> list[dict[str, str]]:
        payload: list[dict[str, str]] = []
        for item in self.items:
            prompt_item = {
                "evidence_id": item.evidence_id,
                "kind": item.kind,
                "text": item.text,
            }
            if item.redirect_name is not None:
                prompt_item["redirect_name"] = item.redirect_name
            payload.append(prompt_item)
        return payload


@dataclass(frozen=True)
class ValidatedQaResult:
    """Candidate fields that passed shape, evidence, and safety checks."""

    result: QaResultType
    answer: str | None
    boundary_message: str | None
    clarification_prompt: str | None
    citations: tuple[EvidenceItem, ...]
    redirect: EvidenceItem | None
