from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from openpyxl import load_workbook
from sqlalchemy import CheckConstraint, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from os_agent_system.core.database import Base, Database
from os_agent_system.modules.content.importer import (
    ContentImportBlocked,
    _review_difficulty_band,
    stage_content_package,
)
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import Question, QuestionGovernance
from os_agent_system.modules.content.validator import validate_content_package

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_WORKBOOK = (
    PROJECT_ROOT
    / "outputs/20260831-beginner-full-path-original"
    / "操作系统课程智能体_初学者原创全路径候选.xlsx"
)
SOURCE_ASSETS = PROJECT_ROOT / "outputs/20260831-beginner-full-path-original/assets"
MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/f4a6c8e0b2d3_final_review_difficulty_band.py"
)


@dataclass(frozen=True)
class CandidatePackage:
    workbook: Path
    assets: Path


@dataclass(frozen=True)
class Task1ProducedV3Contract:
    marker_column: str
    marker: str
    band_column: str
    band_labels: dict[str, str]


@cache
def _task1_produced_v3_contract() -> Task1ProducedV3Contract:
    node = shutil.which("node")
    assert node is not None, "Node.js is required to exercise the Task 1 producer"
    producer = PROJECT_ROOT / "scripts/beginner_full_path/build_workbook.mjs"
    script = """
import { pathToFileURL } from "node:url";
const { appendSourceLedger, updateGovernanceRows } = await import(
  pathToFileURL(process.env.TASK1_BUILD_WORKBOOK).href,
);
const ledgerRows = [[
  "资料ID", "资料类别", "文件名", "格式", "权威级别", "使用状态", "清洗状态",
  "审核状态", "适用人群", "规模", "大小KB", "修改日期", "质量说明", "绝对路径",
]];
appendSourceLedger(ledgerRows, "/task1-producer-root", "fixture-tree");
const markerColumn = ledgerRows[0].at(-1);
const markerRow = ledgerRows.find((row) => row[0] === "SRC-BEGIN-FULL-ORIGINAL");
const headers = [
  "题目ID", "标准题型", "图表状态", "图表资产ID", "自动评分资格", "评分限制",
  "题源治理状态", "替代原题ID", "替代题ID", "题源风险说明", "重复组",
  "推荐主版本", "默认组卷资格", "治理说明",
];
const ids = ["Q-BAND-FOUNDATION", "Q-BAND-CORE", "Q-BAND-CHALLENGE", "Q-BAND-EXCLUDED"];
const rows = [headers, ...ids.map((id) => [id])];
const audit = ids.map((question_id, index) => ({
  question_id,
  status: index === 3 ? "excluded" : "eligible",
  answer_policy: "auto",
  risk_note: null,
}));
const reviewGovernance = new Map([
  ["Q-BAND-FOUNDATION", { review_difficulty_band: "foundation" }],
  ["Q-BAND-CORE", { review_difficulty_band: "core" }],
  ["Q-BAND-CHALLENGE", { review_difficulty_band: "challenge" }],
]);
updateGovernanceRows(rows, [], audit, reviewGovernance);
const bandColumn = rows[0].length - 1;
const bandColumnName = rows[0][bandColumn];
const labels = Object.fromEntries(
  rows.slice(1).map((row) => [row[0], row[bandColumn]]),
);
console.log(JSON.stringify({
  markerColumn,
  marker: markerRow.at(-1),
  bandColumn: bandColumnName,
  labels,
}));
"""
    result = subprocess.run(
        [node, "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        env={**os.environ, "TASK1_BUILD_WORKBOOK": str(producer)},
        text=True,
    )
    produced = json.loads(result.stdout)
    return Task1ProducedV3Contract(
        marker_column=str(produced["markerColumn"]),
        marker=str(produced["marker"]),
        band_column=str(produced["bandColumn"]),
        band_labels={
            "foundation": str(produced["labels"]["Q-BAND-FOUNDATION"]),
            "core": str(produced["labels"]["Q-BAND-CORE"]),
            "challenge": str(produced["labels"]["Q-BAND-CHALLENGE"]),
        },
    )


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "final_review_difficulty_band_migration",
        MIGRATION_PATH,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _candidate_package(
    tmp_path: Path,
    *,
    question_id: str | None = None,
    band: str | None = None,
    exclude_chapter: str | None = None,
    isolate_excluded_chapter: bool = False,
    exclude_one_candidate: bool = False,
    remove_governance_chapter: str | None = None,
    blank_question_chapter_id: str | None = None,
    drop_question_chapter_header: bool = False,
    v3_contract: str = "complete",
) -> CandidatePackage:
    workbook_path = tmp_path / "candidate.xlsx"
    workbook = load_workbook(SOURCE_WORKBOOK, read_only=False, data_only=False)
    governance = workbook["题目治理"]
    questions = workbook["题库"]
    source_ledger = workbook["资料台账"]
    produced_contract = _task1_produced_v3_contract()
    governance_headers = {
        str(cell.value): cell.column
        for cell in governance[1]
        if cell.value is not None
    }
    if produced_contract.band_column not in governance_headers:
        band_column = governance.max_column + 1
        governance.cell(1, band_column).value = produced_contract.band_column
    else:
        band_column = governance_headers[produced_contract.band_column]
    governance_headers[produced_contract.band_column] = band_column
    ledger_headers = {
        str(cell.value): cell.column
        for cell in source_ledger[1]
        if cell.value is not None
    }
    if produced_contract.marker_column not in ledger_headers:
        marker_column = source_ledger.max_column + 1
        source_ledger.cell(1, marker_column).value = produced_contract.marker_column
    else:
        marker_column = ledger_headers[produced_contract.marker_column]
    source_row = next(
        row
        for row in range(2, source_ledger.max_row + 1)
        if source_ledger.cell(row, ledger_headers["资料ID"]).value
        == "SRC-BEGIN-FULL-ORIGINAL"
    )
    source_ledger.cell(source_row, marker_column).value = produced_contract.marker
    question_headers = {
        str(cell.value): cell.column
        for cell in questions[1]
        if cell.value is not None
    }
    chapters = {
        str(questions.cell(row, question_headers["题目ID"]).value): str(
            questions.cell(row, question_headers["章节"]).value
        )
        for row in range(2, questions.max_row + 1)
        if questions.cell(row, question_headers["题目ID"]).value is not None
    }
    eligible_by_chapter: dict[str, int] = {}
    candidate_question_ids: set[str] = set()
    rows_to_remove: list[int] = []
    for row in range(2, governance.max_row + 1):
        candidate_id = str(governance.cell(row, governance_headers["题目ID"]).value)
        eligible = governance.cell(
            row, governance_headers["默认组卷资格"]
        ).value == "是"
        if not eligible:
            rows_to_remove.append(row)
            continue
        candidate_question_ids.add(candidate_id)
        if chapters[candidate_id] == remove_governance_chapter:
            rows_to_remove.append(row)
            continue
        chapter_position = eligible_by_chapter.get(chapters[candidate_id], 0)
        eligible_by_chapter[chapters[candidate_id]] = chapter_position + 1
        machine_band = (
            "foundation"
            if chapter_position < 3
            else "core"
            if chapter_position < 6
            else "challenge"
            if chapter_position < 9
            else "core"
        )
        governance.cell(row, band_column).value = produced_contract.band_labels[machine_band]
        if candidate_id == question_id:
            governance.cell(row, band_column).value = band
        if exclude_one_candidate and chapter_position == 9:
            governance.cell(row, governance_headers["默认组卷资格"]).value = "否"
            governance.cell(row, band_column).value = None
        if chapters[candidate_id] == exclude_chapter:
            governance.cell(row, governance_headers["默认组卷资格"]).value = "否"
            governance.cell(row, band_column).value = None
            if isolate_excluded_chapter:
                governance.cell(row, governance_headers["题源治理状态"]).value = "隔离"
    for row in reversed(rows_to_remove):
        governance.delete_rows(row)
    fallback_chapter = next(iter(eligible_by_chapter))
    for row in range(2, questions.max_row + 1):
        question_id = str(questions.cell(row, question_headers["题目ID"]).value)
        if question_id not in candidate_question_ids:
            questions.cell(row, question_headers["章节"]).value = fallback_chapter
    if v3_contract == "legacy":
        source_ledger.delete_cols(marker_column)
        governance.delete_cols(band_column)
    elif v3_contract == "marker_without_band":
        governance.delete_cols(band_column)
    elif v3_contract == "band_without_marker":
        source_ledger.delete_cols(marker_column)
    elif v3_contract == "invalid_marker":
        source_ledger.cell(source_row, marker_column).value = (
            f"{produced_contract.marker}-invalid"
        )
    elif v3_contract == "mistyped_canonical":
        source_ledger.cell(source_row, ledger_headers["资料ID"]).value = (
            "SRC-BEGIN-FULL-ORIGINAL-typo"
        )
    else:
        assert v3_contract == "complete"
    if blank_question_chapter_id is not None:
        question_row = next(
            row
            for row in range(2, questions.max_row + 1)
            if questions.cell(row, question_headers["题目ID"]).value
            == blank_question_chapter_id
        )
        questions.cell(question_row, question_headers["章节"]).value = ""
    if drop_question_chapter_header:
        questions.delete_cols(question_headers["章节"])
    workbook.save(workbook_path)
    return CandidatePackage(workbook=workbook_path, assets=SOURCE_ASSETS)


def _migration_tables(connection) -> None:
    connection.execute(text("CREATE TABLE question_governance (id TEXT PRIMARY KEY)"))
    connection.execute(text("CREATE TABLE stage_attempts (id TEXT PRIMARY KEY)"))


def test_eligible_question_requires_review_difficulty_band(tmp_path: Path) -> None:
    package = _candidate_package(
        tmp_path,
        question_id="Q-BEGIN-FULL-001",
        band="",
    )

    report = validate_content_package(package.workbook, package.assets)

    assert "final_review_difficulty_band_missing" in {
        finding.code for finding in report.findings
    }


def test_v3_validator_requires_one_approved_complete_rubric_for_rubric_assisted_question(
    tmp_path: Path,
) -> None:
    package = _candidate_package(tmp_path)
    workbook = load_workbook(package.workbook, read_only=False, data_only=False)
    governance = workbook["题目治理"]
    rubrics = workbook["评分量规"]
    governance_headers = {
        str(cell.value): cell.column
        for cell in governance[1]
        if cell.value is not None
    }
    rubric_headers = {
        str(cell.value): cell.column for cell in rubrics[1] if cell.value is not None
    }
    rubric_question_ids = {
        str(rubrics.cell(row, rubric_headers["题目ID"]).value)
        for row in range(2, rubrics.max_row + 1)
        if rubrics.cell(row, rubric_headers["题目ID"]).value is not None
    }
    candidate_row = next(
        row
        for row in range(2, governance.max_row + 1)
        if governance.cell(row, governance_headers["默认组卷资格"]).value == "是"
        and str(governance.cell(row, governance_headers["题目ID"]).value)
        not in rubric_question_ids
    )
    question_id = str(
        governance.cell(candidate_row, governance_headers["题目ID"]).value
    )
    governance.cell(
        candidate_row, governance_headers["自动评分资格"]
    ).value = "量规辅助"
    rubric_row = rubrics.max_row + 1

    def set_rubric(row: int, *, rubric_id: str, status: str, points: str) -> None:
        rubrics.cell(row, rubric_headers["量规ID"]).value = rubric_id
        rubrics.cell(row, rubric_headers["题目ID"]).value = question_id
        rubrics.cell(row, rubric_headers["总分"]).value = 10
        rubrics.cell(row, rubric_headers["得分点与分值"]).value = points
        rubrics.cell(row, rubric_headers["审核状态"]).value = status

    def save_and_reload() -> None:
        nonlocal workbook, rubrics
        image_count = sum(len(sheet._images) for sheet in workbook)
        workbook.save(package.workbook)
        workbook.close()
        # openpyxl consumes the embedded image streams on save. Reopen them
        # for the next mutation instead of stripping images to make the test pass.
        workbook = load_workbook(package.workbook, read_only=False, data_only=False)
        assert sum(len(sheet._images) for sheet in workbook) == image_count
        rubrics = workbook["评分量规"]

    set_rubric(
        rubric_row,
        rubric_id="RB-DRAFT",
        status="draft",
        points="完整得分点",
    )
    save_and_reload()
    report = validate_content_package(package.workbook, package.assets)
    assert "runtime_grading_coverage_incomplete" in {
        finding.code for finding in report.findings
    }

    set_rubric(
        rubric_row,
        rubric_id="RB-APPROVED",
        status="approved",
        points="完整得分点",
    )
    save_and_reload()
    report = validate_content_package(package.workbook, package.assets)
    assert "runtime_grading_coverage_incomplete" not in {
        finding.code for finding in report.findings
    }

    set_rubric(
        rubric_row + 1,
        rubric_id="RB-DUPLICATE",
        status="approved",
        points="完整得分点",
    )
    save_and_reload()
    report = validate_content_package(package.workbook, package.assets)
    assert "runtime_grading_coverage_incomplete" in {
        finding.code for finding in report.findings
    }
    workbook.close()


def test_legacy_beginner_candidate_skips_final_review_v3_validation(
    tmp_path: Path,
) -> None:
    package = _candidate_package(tmp_path, v3_contract="legacy")

    report = validate_content_package(package.workbook, package.assets)

    assert report.status == "ready"
    assert not {
        finding.code
        for finding in report.findings
        if finding.code.startswith("final_review_")
    }


@pytest.mark.parametrize(
    "v3_contract",
    ["marker_without_band", "band_without_marker", "invalid_marker"],
)
def test_partial_or_invalid_v3_signals_fail_closed(
    tmp_path: Path,
    v3_contract: str,
) -> None:
    package = _candidate_package(tmp_path, v3_contract=v3_contract)

    report = validate_content_package(package.workbook, package.assets)

    finding = next(
        finding
        for finding in report.findings
        if finding.code == "final_review_v3_contract_incomplete"
    )
    assert finding.severity == "error"


def test_exact_v3_contract_requires_question_chapter_header(tmp_path: Path) -> None:
    package = _candidate_package(tmp_path, drop_question_chapter_header=True)

    report = validate_content_package(package.workbook, package.assets)

    finding = next(
        finding
        for finding in report.findings
        if finding.code == "final_review_v3_contract_incomplete"
    )
    assert finding.details["question_chapter_header_present"] is False


def test_exact_v3_contract_rejects_blank_inventory_question_chapter(
    tmp_path: Path,
) -> None:
    package = _candidate_package(
        tmp_path,
        blank_question_chapter_id="Q-BEGIN-FULL-001",
    )

    report = validate_content_package(package.workbook, package.assets)

    finding = next(
        finding
        for finding in report.findings
        if finding.code == "final_review_question_chapter_missing"
    )
    assert finding.details["question_id"] == "Q-BEGIN-FULL-001"


def test_rebuilt_v3_candidate_ignores_excluded_legacy_chapter_aliases() -> None:
    report = validate_content_package(SOURCE_WORKBOOK, SOURCE_ASSETS)
    legacy_excluded_aliases = {
        "存储器管理",
        "文件管理",
        "磁盘存储器的管理",
        "虚拟存储器",
        "输入输出系统",
        "进程的描述与控制",
    }
    incomplete_chapters = {
        str(finding.details["chapter"])
        for finding in report.findings
        if finding.code == "final_review_chapter_inventory_incomplete"
    }

    assert not incomplete_chapters & legacy_excluded_aliases
    assert report.status == "ready"


def test_reserved_v3_signals_fail_closed_when_canonical_source_id_is_mistyped(
    database: Database,
    tmp_path: Path,
) -> None:
    package = _candidate_package(
        tmp_path,
        question_id="Q-BEGIN-FULL-001",
        band="坏档",
        v3_contract="mistyped_canonical",
    )

    report = validate_content_package(package.workbook, package.assets)

    assert "final_review_v3_contract_incomplete" in {
        finding.code for finding in report.findings
    }
    with database.session_factory.begin() as session:
        with pytest.raises(ContentImportBlocked):
            stage_content_package(
                session,
                package.workbook,
                package.assets,
                "mistyped-v3-canonical-source",
            )
        assert session.scalar(select(func.count()).select_from(QuestionGovernance)) == 0


def test_importer_rejects_unknown_non_empty_review_band() -> None:
    with pytest.raises(ValueError, match="unknown_final_review_difficulty_band"):
        _review_difficulty_band("坏档")


def test_excluded_question_may_keep_review_band_null(
    database: Database,
    tmp_path: Path,
) -> None:
    package = _candidate_package(tmp_path, exclude_one_candidate=True)

    with database.session_factory.begin() as session:
        result = stage_content_package(
            session,
            package.workbook,
            package.assets,
            "final-review-v3-excluded-null",
        )

    assert result.validation_status == "ready"
    with database.session_factory() as session:
        excluded = list(
            session.scalars(
                select(QuestionGovernance).where(
                    QuestionGovernance.content_version_id == result.content_version_id,
                    QuestionGovernance.default_pool_eligible.is_(False),
                )
            )
        )
    assert excluded and excluded[0].review_difficulty_band is None


def test_importer_maps_review_band_and_it_changes_materialization_digest(
    database: Database,
    tmp_path: Path,
) -> None:
    package = _candidate_package(tmp_path)

    with database.session_factory.begin() as session:
        result = stage_content_package(
            session,
            package.workbook,
            package.assets,
            "final-review-v3-import",
        )
        governance_rows = list(
            session.scalars(
                select(QuestionGovernance).where(
                QuestionGovernance.content_version_id == result.content_version_id,
                QuestionGovernance.default_pool_eligible.is_(True),
                )
            )
        )
        assert {
            governance.review_difficulty_band for governance in governance_rows
        } >= {
            "foundation",
            "core",
            "challenge",
        }
        first_digest = content_materialization_sha256(session, result.content_version_id)
        governance = session.scalar(
            select(QuestionGovernance)
            .join(Question, Question.id == QuestionGovernance.question_id)
            .where(
                QuestionGovernance.content_version_id == result.content_version_id,
                Question.source_id == "Q-BEGIN-FULL-001",
            )
        )
        assert governance is not None
        assert governance.review_difficulty_band != "challenge"
        governance.review_difficulty_band = "challenge"
        session.flush()
        second_digest = content_materialization_sha256(session, result.content_version_id)

    assert first_digest != second_digest


def test_excluded_candidate_chapter_still_fails_final_review_inventory(
    tmp_path: Path,
) -> None:
    workbook = load_workbook(SOURCE_WORKBOOK, read_only=False, data_only=False)
    questions = workbook["题库"]
    governance = workbook["题目治理"]
    question_headers = {
        str(cell.value): cell.column for cell in questions[1] if cell.value is not None
    }
    governance_headers = {
        str(cell.value): cell.column for cell in governance[1] if cell.value is not None
    }
    chapters_by_question = {
        str(questions.cell(row, question_headers["题目ID"]).value): str(
            questions.cell(row, question_headers["章节"]).value
        )
        for row in range(2, questions.max_row + 1)
        if questions.cell(row, question_headers["题目ID"]).value is not None
    }
    target_chapter = next(
        chapters_by_question[
            str(governance.cell(row, governance_headers["题目ID"]).value)
        ]
        for row in range(2, governance.max_row + 1)
        if governance.cell(row, governance_headers["默认组卷资格"]).value == "是"
    )
    package = _candidate_package(
        tmp_path,
        remove_governance_chapter=target_chapter,
    )

    report = validate_content_package(package.workbook, package.assets)
    inventory = next(
        finding
        for finding in report.findings
        if finding.code == "final_review_chapter_inventory_incomplete"
        and finding.details["chapter"] == target_chapter
    )

    assert inventory.details["eligible_question_count"] == 0
    assert inventory.details["band_counts"] == {
        "foundation": 0,
        "core": 0,
        "challenge": 0,
    }


def test_orm_metadata_matches_the_review_band_check_constraint(
    sqlite_engine: Engine,
) -> None:
    constraint = next(
        constraint
        for constraint in QuestionGovernance.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    )

    assert constraint.name == "ck_question_governance_review_difficulty_band"
    assert str(constraint.sqltext) == (
        "review_difficulty_band IS NULL OR review_difficulty_band "
        "IN ('foundation', 'core', 'challenge')"
    )
    Base.metadata.create_all(sqlite_engine)
    with sqlite_engine.begin() as connection, pytest.raises(IntegrityError):
        connection.execute(
            QuestionGovernance.__table__.insert().values(
                id="invalid-band",
                content_version_id="version",
                question_id="question",
                standardized_type="single_choice",
                auto_score_eligibility="eligible",
                source_governance_status="approved",
                default_pool_eligible=True,
                review_difficulty_band="advanced",
            )
        )


def test_migration_extends_the_planned_head_and_orm_contract() -> None:
    migration = _migration_module()

    assert migration.revision == "f4a6c8e0b2d3"
    assert migration.down_revision == "e1b3d5f7a9c2"
    assert QuestionGovernance.__table__.c.review_difficulty_band.nullable is True


def test_migration_upgrade_preserves_null_and_enforces_review_band_values(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _migration_tables(connection)
        connection.execute(text("INSERT INTO question_governance (id) VALUES ('G-1')"))
        connection.execute(text("INSERT INTO stage_attempts (id) VALUES ('A-1')"))
        migration.op = Operations(MigrationContext.configure(connection))

        migration.upgrade()

        governance_columns = {
            column["name"]: column
            for column in inspect(connection).get_columns("question_governance")
        }
        attempt_columns = {
            column["name"]: column
            for column in inspect(connection).get_columns("stage_attempts")
        }
        assert governance_columns["review_difficulty_band"]["nullable"] is True
        assert attempt_columns["composition_snapshot"]["nullable"] is True
        assert connection.scalar(
            text(
                "SELECT review_difficulty_band FROM question_governance "
                "WHERE id = 'G-1'"
            )
        ) is None
        assert connection.scalar(
            text("SELECT composition_snapshot FROM stage_attempts WHERE id = 'A-1'")
        ) is None
        for value in (None, "foundation", "core", "challenge"):
            connection.execute(
                text(
                    "INSERT INTO question_governance (id, review_difficulty_band) "
                    "VALUES (:id, :value)"
                ),
                {"id": f"G-{value}", "value": value},
            )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO question_governance (id, review_difficulty_band) "
                    "VALUES ('G-invalid', 'advanced')"
                )
            )


def test_migration_safe_sqlite_downgrade_removes_both_columns(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _migration_tables(connection)
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()

        migration.downgrade()

        governance_columns = {
            column["name"] for column in inspect(connection).get_columns("question_governance")
        }
        attempt_columns = {
            column["name"] for column in inspect(connection).get_columns("stage_attempts")
        }
    assert "review_difficulty_band" not in governance_columns
    assert "composition_snapshot" not in attempt_columns


def test_migration_locks_postgres_tables_before_downgrade_safety_reads() -> None:
    migration = _migration_module()

    class Result:
        def first(self):
            return None

    class Dialect:
        name = "postgresql"

    class Bind:
        dialect = Dialect()

        def __init__(self) -> None:
            self.calls: list[str] = []

        def execute(self, statement):
            self.calls.append(str(statement))
            return Result()

    bind = Bind()
    migration._prepare_safe_downgrade(bind)

    assert bind.calls[0] == (
        "LOCK TABLE question_governance, stage_attempts IN ACCESS EXCLUSIVE MODE"
    )
    assert "SELECT 1 FROM question_governance" in bind.calls[1]
    assert "SELECT 1 FROM stage_attempts" in bind.calls[2]


@pytest.mark.parametrize(
    ("table_name", "column_name", "value"),
    [
        ("question_governance", "review_difficulty_band", "core"),
        ("stage_attempts", "composition_snapshot", '{"composition_digest":"a"}'),
    ],
)
def test_migration_downgrade_refuses_non_null_final_review_facts(
    sqlite_engine: Engine,
    table_name: str,
    column_name: str,
    value: str,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        _migration_tables(connection)
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        connection.execute(
            text(f"INSERT INTO {table_name} (id, {column_name}) VALUES ('row-1', :value)"),
            {"value": value},
        )

        with pytest.raises(
            RuntimeError,
            match="final_review_difficulty_band_downgrade_unsafe",
        ):
            migration.downgrade()
