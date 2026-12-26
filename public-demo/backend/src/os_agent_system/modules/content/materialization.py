from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.core.database import Base
from os_agent_system.modules import models as domain_models  # noqa: F401

DIRECT_CONTENT_TABLES = (
    "content_assets",
    "content_staging_rows",
    "knowledge_points",
    "knowledge_relations",
    "layered_contents",
    "teaching_content_blocks",
    "questions",
    "question_governance",
    "rubrics",
    "learning_stages",
    "learning_stage_knowledge_points",
    "stage_blueprints",
    "remediation_routes",
)


def _json_default(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _canonical_row(row: dict[str, Any]) -> str:
    return json.dumps(
        row,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    )


def content_materialization_sha256(
    session: Session,
    content_version_id: str,
) -> str:
    digest = hashlib.sha256()
    for table_name in DIRECT_CONTENT_TABLES:
        table = Base.metadata.tables[table_name]
        rows = [
            _canonical_row(dict(row._mapping))
            for row in session.execute(
                select(table).where(
                    table.c.content_version_id == content_version_id
                )
            )
        ]
        if table_name == "teaching_content_blocks" and not rows:
            continue
        digest.update(f"{table_name}\n".encode())
        for row in sorted(rows):
            digest.update(row.encode())
            digest.update(b"\n")

    link_table = Base.metadata.tables["question_knowledge_points"]
    question_table = Base.metadata.tables["questions"]
    link_rows = [
        _canonical_row(dict(row._mapping))
        for row in session.execute(
            select(link_table)
            .join(
                question_table,
                question_table.c.id == link_table.c.question_id,
            )
            .where(
                question_table.c.content_version_id == content_version_id
            )
        )
    ]
    digest.update(b"question_knowledge_points\n")
    for row in sorted(link_rows):
        digest.update(row.encode())
        digest.update(b"\n")
    return digest.hexdigest()
