"""Append validated course roster entries without overwriting existing bindings."""
from __future__ import annotations

import csv
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import Course
from os_agent_system.modules.identity.models import StudentRosterEntry


class RosterImportError(ValueError):
    pass


def _columns(headers: list[object]) -> tuple[int, int]:
    names = [str(item).strip() if item is not None else "" for item in headers]
    number = [i for i, name in enumerate(names) if name in {"学号", "student_number"}]
    full_name = [i for i, name in enumerate(names) if name in {"姓名", "full_name"}]
    if len(number) != 1 or len(full_name) != 1:
        raise RosterImportError("roster_headers_invalid")
    return number[0], full_name[0]


def _validated_rows(rows: list[tuple[object, object]]) -> list[tuple[str, str]]:
    if not rows or len(rows) > 10000:
        raise RosterImportError("roster_size_invalid")
    output: list[tuple[str, str]] = []
    seen: set[str] = set()
    for number, full_name in rows:
        if not isinstance(number, str) or not isinstance(full_name, str):
            raise RosterImportError("roster_fields_must_be_text")
        number, full_name = number.strip(), full_name.strip()
        if (not 1 <= len(number) <= 80 or not 1 <= len(full_name) <= 120
                or any(ord(c) < 32 for c in number + full_name)):
            raise RosterImportError("roster_fields_invalid")
        if number in seen:
            raise RosterImportError("roster_duplicate_number")
        seen.add(number)
        output.append((number, full_name))
    return output


def read_roster_file(path: Path, *, sheet: str | None = None) -> list[tuple[str, str]]:
    if not path.is_file() or path.stat().st_size > 10 * 1024 * 1024:
        raise RosterImportError("roster_file_invalid")
    rows: list[tuple[object, object]] = []
    if path.suffix.lower() == ".csv":
        if sheet is not None:
            raise RosterImportError("roster_sheet_invalid")
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file)
            number_col, name_col = _columns(next(reader, []))
            for row in reader:
                if not any(item.strip() for item in row):
                    continue
                if max(number_col, name_col) >= len(row):
                    raise RosterImportError("roster_row_invalid")
                rows.append((row[number_col], row[name_col]))
                if len(rows) > 10000:
                    raise RosterImportError("roster_size_invalid")
    elif path.suffix.lower() == ".xlsx":
        workbook = load_workbook(path, read_only=True, data_only=False)
        try:
            if sheet is None and len(workbook.sheetnames) != 1:
                raise RosterImportError("roster_sheet_required")
            if sheet is not None and sheet not in workbook.sheetnames:
                raise RosterImportError("roster_sheet_invalid")
            worksheet = workbook[sheet or workbook.sheetnames[0]]
            iterator = worksheet.iter_rows()
            header = next(iterator, ())
            number_col, name_col = _columns([cell.value for cell in header])
            for row in iterator:
                if max(number_col, name_col) >= len(row):
                    raise RosterImportError("roster_row_invalid")
                number, name = row[number_col], row[name_col]
                if number.value is None and name.value is None:
                    continue
                if number.data_type == "f" or name.data_type == "f":
                    raise RosterImportError("roster_formulas_not_allowed")
                rows.append((number.value, name.value))
                if len(rows) > 10000:
                    raise RosterImportError("roster_size_invalid")
        finally:
            workbook.close()
    else:
        raise RosterImportError("roster_file_type_invalid")
    return _validated_rows(rows)


def import_roster(
    db: Session, *, course_id: str, rows: list[tuple[str, str]], apply: bool = False,
) -> dict[str, int | bool]:
    rows = _validated_rows(rows)
    active_course = db.scalar(
        select(Course.id).where(Course.id == course_id, Course.status == "active")
    )
    if active_course is None:
        raise RosterImportError("roster_course_unavailable")
    existing = dict(db.execute(
        select(StudentRosterEntry.student_number, StudentRosterEntry.full_name)
        .where(StudentRosterEntry.course_id == course_id)
    ).all())
    if any(number in existing and existing[number] != name for number, name in rows):
        raise RosterImportError("roster_existing_name_conflict")
    additions = [(number, name) for number, name in rows if number not in existing]
    if apply and additions:
        db.execute(insert(StudentRosterEntry.__table__), [
            {"course_id": course_id, "student_number": number, "full_name": name}
            for number, name in additions
        ])
    return {"total": len(rows), "new": len(additions),
            "unchanged": len(rows) - len(additions), "applied": apply}
