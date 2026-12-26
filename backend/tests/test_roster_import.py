from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.identity.models import StudentRosterEntry
from os_agent_system.modules.identity.roster_import import (
    RosterImportError,
    import_roster,
    read_roster_file,
)


def test_synthetic_roster_dry_run_is_idempotent_and_never_overwrites(
    database: Database, seeded_ids: dict[str, str],
) -> None:
    source = Path(__file__).parent / "fixtures/synthetic_student_roster.csv"
    rows = read_roster_file(source)
    with database.session_factory.begin() as db:
        dry_run = import_roster(db, course_id=seeded_ids["course_id"], rows=rows)
        assert dry_run == {"total": 3, "new": 3, "unchanged": 0, "applied": False}
        assert db.scalar(select(func.count()).select_from(StudentRosterEntry)) == 0
        applied = import_roster(db, course_id=seeded_ids["course_id"], rows=rows, apply=True)
        assert applied["new"] == 3 and applied["applied"] is True
    with database.session_factory.begin() as db:
        repeat = import_roster(db, course_id=seeded_ids["course_id"], rows=rows, apply=True)
        assert repeat["new"] == 0 and repeat["unchanged"] == 3
        with pytest.raises(RosterImportError, match="roster_existing_name_conflict"):
            import_roster(db, course_id=seeded_ids["course_id"],
                          rows=[("TEST0001", "不同姓名"), ("TEST0004", "示例丁")], apply=True)
        assert db.scalar(select(func.count()).select_from(StudentRosterEntry)) == 3


def test_excel_requires_text_student_numbers_and_rejects_formulas(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["学号", "姓名"])
    sheet.append(["00123", "示例甲"])
    workbook.save(path)
    assert read_roster_file(path) == [("00123", "示例甲")]
    sheet.cell(2, 1, 123)
    workbook.save(path)
    with pytest.raises(RosterImportError, match="roster_fields_must_be_text"):
        read_roster_file(path)
    sheet.cell(2, 1, "=1+1")
    workbook.save(path)
    with pytest.raises(RosterImportError, match="roster_formulas_not_allowed"):
        read_roster_file(path)
    workbook.close()
