"""Local-only self-check contract. Does not bind shared content or create attempts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from os_agent_system.modules.learning.school_final_bank import (
    ALGORITHM_VERSION,
    BANK_SHA256,
    SchoolFinalBank,
    SchoolQuestion,
    SchoolTopic,
)

BankMode = Literal["foundation", "writing", "problem"]
MODE_KINDS = {"foundation": "choice", "writing": "written", "problem": "problem"}


class SchoolFinalLocalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: str
    mode: BankMode = "foundation"
    question_count: int = Field(default=8, strict=True, ge=1, le=59)
    random_seed: int = Field(default=23, strict=True, ge=0, le=2**32 - 1)
    chapter_order: int | None = Field(default=None, strict=True, ge=1, le=8)
    topic_ids: tuple[str, ...] = Field(default=(), max_length=38)
    exclude_ids: tuple[str, ...] = Field(default=(), max_length=59)


class LocalSource(BaseModel):
    id: str
    filename: str
    sha256: str


class LocalChapter(BaseModel):
    chapter_order: int
    chapter: str
    counts: dict[str, int]


class LocalTopic(SchoolTopic):
    counts: dict[str, int]


class SchoolFinalLocalCatalog(BaseModel):
    bank_id: str
    bank_sha256: str
    algorithm_version: str
    course_id: str
    question_count: int
    counts: dict[str, int]
    sources: list[LocalSource]
    chapters: list[LocalChapter]
    topics: list[LocalTopic]
    legacy_excluded_count: int
    formal_grading: Literal[False] = False


class SchoolFinalLocalSelection(BaseModel):
    bank_id: str
    bank_sha256: str
    algorithm_version: str
    mode: BankMode
    random_seed: int
    available: int
    questions: tuple[SchoolQuestion, ...]
    formal_grading: Literal[False] = False


def local_bank_catalog(bank: SchoolFinalBank) -> SchoolFinalLocalCatalog:
    def counts(questions: list[SchoolQuestion]) -> dict[str, int]:
        return {mode: sum(q.kind == kind for q in questions) for mode, kind in MODE_KINDS.items()}

    return SchoolFinalLocalCatalog(
        bank_id=bank.bank_id,
        bank_sha256=BANK_SHA256,
        algorithm_version=ALGORITHM_VERSION,
        course_id=bank.course_id,
        question_count=len(bank.questions),
        counts=counts(list(bank.questions)),
        sources=[LocalSource(id=s.id, filename=s.filename, sha256=s.sha256) for s in bank.sources],
        chapters=[
            LocalChapter(
                chapter_order=number,
                chapter=next(q.chapter for q in bank.questions if q.chapter_order == number),
                counts=counts([q for q in bank.questions if q.chapter_order == number]),
            )
            for number in range(1, 9)
        ],
        topics=[
            LocalTopic(
                **t.model_dump(), counts=counts([q for q in bank.questions if t.id in q.topic_ids])
            )
            for t in bank.topics
        ],
        legacy_excluded_count=len(bank.legacy_excluded_ids),
    )
