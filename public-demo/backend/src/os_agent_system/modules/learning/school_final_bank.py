"""An isolated, source-bound school bank. Does not activate a course or grade essays.

The old V2/V3 algorithms remain intact for historical evidence. This selector
only accepts this independently reviewed bank and never falls back to that pool.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.materialization import content_materialization_sha256
from os_agent_system.modules.content.models import (
    ContentStagingRow,
    ContentVersion,
    Question,
    QuestionGovernance,
)
from os_agent_system.modules.learning.school_final_sources import NETWORK_PAPER_NAMES

BANK_FILE = Path(__file__).with_name("data") / "school_final_bank_v1.json"
CORRECTIONS_FILE = (
    Path(__file__).with_name("data") / "school_final_legacy_source_corrections_v1.json"
)
BANK_SHA256 = "adbff61129d4df7f9692a3eaeae7680eefc1c6ec80ca2df21b7d883fdf7481d9"
# The reviewed distribution removes local provenance paths. Keep the original
# bank identity for compatibility with the synthetic seed; verify the actual
# distributed bytes independently. This snapshot is not a production upgrade.
DISTRIBUTION_BANK_SHA256 = "fccc9c76b76841d3d0dc3cd96348d617be0e6ce8927f3e6654e570e5d34f5eee"
ALGORITHM_VERSION = "school-final-selection-v1"


class FrozenBankModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SchoolSource(FrozenBankModel):
    id: str
    filename: str
    path: str  # Audit provenance only; the backend never opens this user path.
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    kind: Literal["teacher_homework", "teacher_scope", "teacher_design", "teacher_slides"]


class SourceReference(FrozenBankModel):
    source_id: str
    locator: str = Field(min_length=1)


class ReviewTarget(FrozenBankModel):
    path: str = Field(pattern=r"^/learn/final/(essentials/[a-z-]+|problems/[a-z-]+|sample)$")
    hash: str = Field(pattern=r"^#teaching-block-[A-Za-z0-9_-]+$")


class QuestionTable(FrozenBankModel):
    caption: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


class QuestionPrompt(FrozenBankModel):
    text: str = Field(min_length=1)
    parts: tuple[str, ...]
    tables: tuple[QuestionTable, ...]


class ChoiceOption(FrozenBankModel):
    id: Literal["A", "B", "C", "D"]
    label: str = Field(min_length=1)
    feedback: str = Field(min_length=1)


class SchoolQuestion(FrozenBankModel):
    id: str = Field(pattern=r"^SF-(CHOICE-\d{2}|WRITTEN-\d{2}|PROBLEM-[a-z-]+|SUPPLEMENT-[a-z-]+)$")
    original_id: str
    kind: Literal["choice", "written", "problem"]
    standardized_type: Literal["选择题", "判断题", "填空题", "简答题", "综合题"]
    chapter_order: int = Field(ge=1, le=8)
    chapter: str
    topic_ids: tuple[str, ...] = Field(min_length=1)
    source_type: Literal["本校老师自测题", "本校老师简答范围", "本校课堂课后原题"]
    prompt: QuestionPrompt
    options: tuple[ChoiceOption, ...]
    answer: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    steps: tuple[str, ...] = Field(min_length=1)
    grading_mode: Literal["objective", "self_check"]
    answer_basis: Literal["teacher_answer_key", "reviewed_teacher_materials"]
    sources: tuple[SourceReference, ...] = Field(min_length=1)
    reviews: tuple[ReviewTarget, ...] = Field(min_length=1)


class SchoolTopic(FrozenBankModel):
    id: str
    title: str
    chapter_order: int = Field(ge=1, le=8)
    path: str


class SchoolFinalBank(FrozenBankModel):
    schema_version: Literal[1]
    bank_id: Literal["school-final-20261022-v1"]
    status: Literal["isolated_candidate"]
    algorithm_version: Literal["school-final-selection-v1"]
    course_id: str
    sources: tuple[SchoolSource, ...]
    questions: tuple[SchoolQuestion, ...]
    source_acceptance_sha256: str
    legacy_correction_sha256: str
    legacy_excluded_ids: tuple[str, ...]
    topics: tuple[SchoolTopic, ...]


class SchoolFinalBankError(ValueError):
    def __init__(self, code: str, *, available: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.available = available


def load_school_final_bank() -> SchoolFinalBank:
    raw = BANK_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DISTRIBUTION_BANK_SHA256:
        raise SchoolFinalBankError("school_final_bank_digest_mismatch")
    bank = SchoolFinalBank.model_validate_json(raw)
    registry = {source.id: source for source in bank.sources}
    topics = {topic.id for topic in bank.topics}
    if (
        len(registry) != 35
        or len(topics) != 38
        or len(bank.questions) != 59
        or len({q.id for q in bank.questions}) != 59
        or len(set(bank.legacy_excluded_ids)) != 89
    ):
        raise SchoolFinalBankError("school_final_bank_inventory_invalid")
    if any(any(name in source.path for name in NETWORK_PAPER_NAMES) for source in bank.sources):
        raise SchoolFinalBankError("school_final_bank_source_unverified")
    for question in bank.questions:
        if not set(question.topic_ids).issubset(topics):
            raise SchoolFinalBankError("school_final_bank_topic_invalid")
        if any(ref.source_id not in registry for ref in question.sources):
            raise SchoolFinalBankError("school_final_bank_source_unverified")
        if any(
            len(row) != len(table.headers) for table in question.prompt.tables for row in table.rows
        ):
            raise SchoolFinalBankError("school_final_bank_table_invalid")
        if question.kind == "choice":
            if (
                tuple(option.id for option in question.options) != ("A", "B", "C", "D")
                or question.answer not in ("A", "B", "C", "D")
                or question.grading_mode != "objective"
            ):
                raise SchoolFinalBankError("school_final_bank_answer_invalid")
        elif question.options or question.grading_mode != "self_check":
            raise SchoolFinalBankError("school_final_subjective_not_auto_scored")
    return bank


@dataclass(frozen=True)
class SchoolFinalSelection:
    bank_id: str
    bank_sha256: str
    algorithm_version: str
    mode: str
    available: int
    questions: tuple[SchoolQuestion, ...]


def select_school_final_questions(
    *,
    mode: Literal["foundation", "writing", "problem"],
    question_count: int,
    random_seed: int,
    chapter_order: int | None = None,
    topic_ids: tuple[str, ...] = (),
    exclude_ids: tuple[str, ...] = (),
) -> SchoolFinalSelection:
    """Select verified questions, balancing chapters without inventing quotas.

    Foundation uses only the 25 choice originals. Writing/problem modes are
    explicitly ungraded self-check; they cannot fill a scored objective deficit.
    """
    if (
        type(question_count) is not int
        or question_count < 1
        or type(random_seed) is not int
        or (
            chapter_order is not None
            and (type(chapter_order) is not int or not 1 <= chapter_order <= 8)
        )
    ):
        raise SchoolFinalBankError("school_final_selection_invalid")
    kinds = {"foundation": "choice", "writing": "written", "problem": "problem"}
    if mode not in kinds:
        raise SchoolFinalBankError("school_final_selection_mode_invalid")
    bank = load_school_final_bank()
    if not set(topic_ids).issubset({topic.id for topic in bank.topics}) or not set(
        exclude_ids
    ).issubset({q.id for q in bank.questions}):
        raise SchoolFinalBankError("school_final_selection_scope_invalid")
    candidates = [
        q
        for q in bank.questions
        if q.kind == kinds[mode]
        and (chapter_order is None or q.chapter_order == chapter_order)
        and (not topic_ids or set(q.topic_ids).intersection(topic_ids))
        and q.id not in exclude_ids
    ]
    if question_count > len(candidates):
        raise SchoolFinalBankError(
            "school_final_verified_pool_insufficient", available=len(candidates)
        )
    rng = random.Random(random_seed)
    pools: dict[int, list[SchoolQuestion]] = {}
    for question in sorted(candidates, key=lambda q: q.id):
        pools.setdefault(question.chapter_order, []).append(question)
    chapters = sorted(pools)
    rng.shuffle(chapters)
    for pool in pools.values():
        rng.shuffle(pool)
    selected: list[SchoolQuestion] = []
    while len(selected) < question_count:
        for chapter in chapters:
            if pools[chapter]:
                selected.append(pools[chapter].pop())
                if len(selected) == question_count:
                    break
    return SchoolFinalSelection(
        bank.bank_id, BANK_SHA256, ALGORITHM_VERSION, mode, len(candidates), tuple(selected)
    )


def question_prompt_text(question: SchoolQuestion) -> str:
    parts = [question.prompt.text, *question.prompt.parts]
    for table in question.prompt.tables:
        parts.append(table.caption)
        parts.append(" | ".join(table.headers))
        parts.extend(" | ".join(row) for row in table.rows)
    return "\n".join(parts)


def question_raw_data(bank: SchoolFinalBank, question: SchoolQuestion) -> dict[str, Any]:
    return {
        "school_final_bank_id": bank.bank_id,
        "school_final_question": question.model_dump(mode="json"),
        "来源文件": "\uff1b".join(
            source.filename
            for source in bank.sources
            if source.id in {ref.source_id for ref in question.sources}
        ),
        "来源类型": question.source_type,
    }


def load_legacy_source_corrections(bank: SchoolFinalBank) -> dict[str, Any]:
    raw = CORRECTIONS_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != bank.legacy_correction_sha256:
        raise SchoolFinalBankError("school_final_corrections_digest_mismatch")
    ledger: dict[str, Any] = json.loads(raw)
    if (
        ledger.get("count") != 89
        or {row["source_id"] for row in ledger["corrections"]} != set(bank.legacy_excluded_ids)
        or len(ledger["corrections"]) != 89
        or any(row["school_final_eligible"] is not False for row in ledger["corrections"])
    ):
        raise SchoolFinalBankError("school_final_corrections_inventory_invalid")
    return ledger


def validate_school_final_candidate(db: Session, version_id: str) -> SchoolFinalBank:
    """Validate a separately staged bank; never accept a label/flag as provenance."""
    bank = load_school_final_bank()
    version = db.get(ContentVersion, version_id)
    if (
        version is None
        or version.status != "staging"
        or version.teacher_approved
        or version.workbook_sha256 != BANK_SHA256
        or version.validation_report.get("school_final_bank_id") != bank.bank_id
        or version.materialization_sha256 != content_materialization_sha256(db, version_id)
    ):
        raise SchoolFinalBankError("school_final_candidate_identity_invalid")
    ledger = load_legacy_source_corrections(bank)
    staging = list(
        db.scalars(
            select(ContentStagingRow).where(ContentStagingRow.content_version_id == version_id)
        )
    )
    if (
        len(staging) != 1
        or staging[0].source_key != "legacy_network_source_corrections"
        or staging[0].payload != ledger
    ):
        raise SchoolFinalBankError("school_final_candidate_corrections_changed")
    rows = list(db.scalars(select(Question).where(Question.content_version_id == version_id)))
    by_id = {q.source_id: q for q in rows}
    if set(by_id) != {q.id for q in bank.questions}:
        raise SchoolFinalBankError("school_final_candidate_question_set_invalid")
    for expected in bank.questions:
        actual = by_id[expected.id]
        if (
            actual.prompt != question_prompt_text(expected)
            or actual.standard_answer != expected.answer
            or actual.explanation != expected.explanation
            or actual.source_type != expected.source_type
            or actual.chapter != expected.chapter
            or actual.question_type != expected.standardized_type
            or actual.audience != "期末复习"
            or actual.review_status != "approved"
            or actual.options != [option.label for option in expected.options]
            or actual.raw_data != question_raw_data(bank, expected)
        ):
            raise SchoolFinalBankError("school_final_candidate_question_changed")
    governance = {
        row.question_id: row
        for row in db.scalars(
            select(QuestionGovernance).where(QuestionGovernance.content_version_id == version_id)
        )
    }
    if set(governance) != {row.id for row in rows}:
        raise SchoolFinalBankError("school_final_candidate_governance_invalid")
    for expected in bank.questions:
        rule = governance[by_id[expected.id].id]
        if (
            rule.standardized_type != expected.standardized_type
            or rule.default_pool_eligible != (expected.kind == "choice")
            or rule.auto_score_eligibility
            != ("eligible" if expected.kind == "choice" else "ineligible")
            or rule.source_governance_status != "verified_school_teacher_source"
        ):
            raise SchoolFinalBankError("school_final_candidate_governance_invalid")
    return bank


def select_school_final_candidate_questions(
    db: Session,
    *,
    version_id: str,
    mode: Literal["foundation", "writing", "problem"],
    question_count: int,
    random_seed: int,
) -> SchoolFinalSelection:
    validate_school_final_candidate(db, version_id)
    return select_school_final_questions(
        mode=mode, question_count=question_count, random_seed=random_seed
    )
