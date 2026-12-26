from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.materialization import content_materialization_sha256
from os_agent_system.modules.content.models import (
    ContentStagingRow,
    ContentVersion,
    CoursePathContentBinding,
    Question,
    QuestionGovernance,
)
from os_agent_system.modules.learning import school_final_bank as bank_module
from os_agent_system.modules.learning.models import StageAttempt
from os_agent_system.modules.learning.school_final_bank import (
    SchoolFinalBankError,
    load_school_final_bank,
    select_school_final_candidate_questions,
    select_school_final_questions,
    validate_school_final_candidate,
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.school_final_bank.stage_candidate import create_candidate  # noqa: E402


def test_bank_covers_actual_teacher_tasks_without_network_or_408_filler() -> None:
    bank = load_school_final_bank()
    assert len(bank.questions) == 59
    assert Counter(q.standardized_type for q in bank.questions) == {
        "选择题": 25,
        "简答题": 18,
        "综合题": 13,
        "填空题": 2,
        "判断题": 1,
    }
    assert {topic.id for topic in bank.topics} == {
        topic for q in bank.questions for topic in q.topic_ids
    }
    assert not ({q.id for q in bank.questions} & set(bank.legacy_excluded_ids))
    assert len(bank.legacy_excluded_ids) == 89
    assert all(
        "王道" not in source.filename and "期末试卷" not in source.filename
        for source in bank.sources
    )
    assert all(q.grading_mode == "self_check" for q in bank.questions if q.kind != "choice")


@pytest.mark.parametrize("seed", [0, 1, 7, 29, 100])
def test_short_foundation_selection_is_deterministic_and_covers_eight_chapters(seed: int) -> None:
    first = select_school_final_questions(mode="foundation", question_count=8, random_seed=seed)
    second = select_school_final_questions(mode="foundation", question_count=8, random_seed=seed)
    assert first == second
    assert {q.chapter_order for q in first.questions} == set(range(1, 9))
    assert all(q.kind == "choice" and q.grading_mode == "objective" for q in first.questions)
    assert len({q.id for q in first.questions}) == 8


def test_capacity_cannot_be_filled_with_subjective_or_external_questions() -> None:
    with pytest.raises(SchoolFinalBankError) as error:
        select_school_final_questions(mode="foundation", question_count=26, random_seed=1)
    assert error.value.code == "school_final_verified_pool_insufficient"
    assert error.value.available == 25
    with pytest.raises(SchoolFinalBankError) as error:
        select_school_final_questions(
            mode="foundation", question_count=4, random_seed=1, chapter_order=8
        )
    assert error.value.available == 3


def test_scope_exclusions_and_self_check_modes_are_explicit() -> None:
    chosen = select_school_final_questions(
        mode="foundation", question_count=1, random_seed=9, topic_ids=("pcb-basics",)
    )
    assert chosen.questions[0].original_id == "TEACHER-PCB-18"
    with pytest.raises(SchoolFinalBankError, match="insufficient"):
        select_school_final_questions(
            mode="foundation",
            question_count=1,
            random_seed=9,
            topic_ids=("pcb-basics",),
            exclude_ids=(chosen.questions[0].id,),
        )
    for mode, count in [("writing", 21), ("problem", 13)]:
        result = select_school_final_questions(mode=mode, question_count=count, random_seed=1)  # type: ignore[arg-type]
        assert all(q.grading_mode == "self_check" for q in result.questions)
    with pytest.raises(SchoolFinalBankError, match="scope_invalid"):
        select_school_final_questions(
            mode="foundation", question_count=1, random_seed=0, topic_ids=("OS408-FAKE",)
        )


@pytest.mark.parametrize("count", [0, -1, True])
def test_invalid_request_does_not_silently_shorten_or_expand(count: int) -> None:
    with pytest.raises(SchoolFinalBankError, match="selection_invalid"):
        select_school_final_questions(mode="foundation", question_count=count, random_seed=1)


def test_bank_file_cannot_be_replaced_by_self_labeled_school_material(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = json.loads(bank_module.BANK_FILE.read_text())
    raw["sources"][0]["filename"] = "伪造的本校真题.docx"
    file = tmp_path / "unverified.json"
    file.write_text(json.dumps(raw))
    monkeypatch.setattr(bank_module, "BANK_FILE", file)
    with pytest.raises(SchoolFinalBankError, match="digest_mismatch"):
        select_school_final_questions(mode="foundation", question_count=1, random_seed=1)


def test_full_question_tables_and_followup_parts_survive() -> None:
    bank = load_school_final_bank()
    by_id = {q.original_id: q for q in bank.questions}
    assert len(by_id["banker"].prompt.parts) == 4
    assert len(by_id["file-linked"].prompt.tables[0].rows) == 5
    assert by_id["file-linked"].prompt.tables[0].rows[-1] == ("10", "0")
    assert len(by_id["file-bitmap"].prompt.parts) == 3
    assert len(by_id["bridge"].prompt.parts) == 3
    assert "100.5" in by_id["file-directory"].answer
    assert "21.2" in by_id["scheduling"].answer and "没有给出时间片" in by_id["scheduling"].answer


@pytest.fixture
def candidate(tmp_path: Path):
    path = tmp_path / "candidate.db"
    receipt = create_candidate(path)
    database = Database("sqlite+pysqlite:///" + str(path))
    yield database, str(receipt["content_version_id"]), path
    database.engine.dispose()


def test_new_version_is_separate_and_does_not_publish_bind_or_create_attempts(candidate) -> None:
    database, version_id, path = candidate
    with database.session_factory() as session:
        bank = validate_school_final_candidate(session, version_id)
        version = session.get(ContentVersion, version_id)
        assert version is not None and version.status == "staging" and not version.teacher_approved
        assert session.scalar(select(func.count()).select_from(Question)) == 59
        assert session.scalar(select(func.count()).select_from(CoursePathContentBinding)) == 0
        assert session.scalar(select(func.count()).select_from(StageAttempt)) == 0
        result = select_school_final_candidate_questions(
            session, version_id=version_id, mode="foundation", question_count=8, random_seed=4
        )
        assert result.bank_id == bank.bank_id
    before = path.read_bytes()
    with pytest.raises(ValueError, match="new_absolute"):
        create_candidate(path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("reset_digest", [False, True])
def test_changed_candidate_answer_is_rejected_even_if_metadata_digest_is_reset(
    candidate,
    reset_digest: bool,
) -> None:
    database, version_id, _ = candidate
    with database.session_factory.begin() as session:
        question = session.scalar(select(Question).where(Question.source_id == "SF-CHOICE-01"))
        assert question is not None
        question.standard_answer = "A"
        session.flush()
        if reset_digest:
            version = session.get(ContentVersion, version_id)
            assert version is not None
            version.materialization_sha256 = content_materialization_sha256(session, version_id)
        with pytest.raises(SchoolFinalBankError):
            select_school_final_candidate_questions(
                session, version_id=version_id, mode="foundation", question_count=1, random_seed=0
            )


def test_subjective_formal_pool_flag_cannot_be_enabled_by_metadata_only(candidate) -> None:
    database, version_id, _ = candidate
    with database.session_factory.begin() as session:
        governance = session.scalar(
            select(QuestionGovernance).where(QuestionGovernance.standardized_type == "简答题")
        )
        assert governance is not None
        governance.default_pool_eligible = True
        session.flush()
        version = session.get(ContentVersion, version_id)
        assert version is not None
        version.materialization_sha256 = content_materialization_sha256(session, version_id)
        with pytest.raises(SchoolFinalBankError, match="governance_invalid"):
            validate_school_final_candidate(session, version_id)


def test_top_level_source_change_cannot_pass_after_recomputing_materialization(candidate) -> None:
    database, version_id, _ = candidate
    with database.session_factory.begin() as session:
        question = session.scalar(select(Question).where(Question.source_id == "SF-CHOICE-01"))
        assert question is not None
        question.raw_data = {**question.raw_data, "来源文件": bank_module.NETWORK_PAPER_NAMES[0]}
        session.flush()
        version = session.get(ContentVersion, version_id)
        assert version is not None
        version.materialization_sha256 = content_materialization_sha256(session, version_id)
        with pytest.raises(SchoolFinalBankError, match="question_changed"):
            validate_school_final_candidate(session, version_id)


def test_all_89_legacy_source_corrections_are_versioned_and_tamper_rejected(candidate) -> None:
    database, version_id, _ = candidate
    with database.session_factory.begin() as session:
        staging = session.scalar(select(ContentStagingRow))
        assert staging is not None and staging.payload["count"] == 89
        bank = load_school_final_bank()
        assert {row["source_id"] for row in staging.payload["corrections"]} == set(
            bank.legacy_excluded_ids
        )
        assert all(row["school_final_eligible"] is False for row in staging.payload["corrections"])
        payload = json.loads(json.dumps(staging.payload))
        payload["corrections"][0]["school_final_eligible"] = True
        staging.payload = payload
        session.flush()
        version = session.get(ContentVersion, version_id)
        assert version is not None
        version.materialization_sha256 = content_materialization_sha256(session, version_id)
        with pytest.raises(SchoolFinalBankError, match="corrections_changed"):
            validate_school_final_candidate(session, version_id)
