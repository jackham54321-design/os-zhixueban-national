"""add ordered stage scope and path-specific learning position

Revision ID: c9f4d2a7e801
Revises: 7e4a1c9b2d60
Create Date: 2026-08-02
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9f4d2a7e801"
down_revision: str | None = "7e4a1c9b2d60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID_SPLITTER = re.compile(r"[,;\uFF0C\uFF1B\u3001|\s]+")


def _split_ids(value: object) -> list[str]:
    if value is None:
        return []
    return [part for part in ID_SPLITTER.split(str(value).strip()) if part]


def _payload(value: object) -> dict[str, object]:
    if isinstance(value, str):
        loaded = json.loads(value)
    else:
        loaded = value
    if not isinstance(loaded, dict):
        raise RuntimeError("learning stage staging payload is not an object")
    return loaded


def upgrade() -> None:
    op.add_column(
        "learning_stage_knowledge_points",
        sa.Column("position", sa.Integer(), nullable=True),
    )

    connection = op.get_bind()
    stage_rows = connection.execute(
        sa.text(
            """
            SELECT ls.id AS stage_id, ls.content_version_id, csr.payload
            FROM learning_stages AS ls
            JOIN content_staging_rows AS csr
              ON csr.content_version_id = ls.content_version_id
             AND csr.sheet_name = '学习阶段'
             AND csr.source_key = ls.source_id
            """
        )
    ).mappings()
    update_position = sa.text(
        """
        UPDATE learning_stage_knowledge_points
        SET position = :position
        WHERE stage_id = :stage_id
          AND knowledge_point_id = (
              SELECT id
              FROM knowledge_points
              WHERE content_version_id = :content_version_id
                AND source_id = :source_id
          )
        """
    )
    for row in stage_rows:
        payload = _payload(row["payload"])
        for position, source_id in enumerate(
            _split_ids(payload.get("知识点ID清单")),
            start=1,
        ):
            result = connection.execute(
                update_position,
                {
                    "position": position,
                    "stage_id": row["stage_id"],
                    "content_version_id": row["content_version_id"],
                    "source_id": source_id,
                },
            )
            if result.rowcount != 1:
                raise RuntimeError(
                    "stage knowledge-point position backfill did not match one row"
                )

    missing_positions = connection.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM learning_stage_knowledge_points
            WHERE position IS NULL
            """
        )
    )
    if missing_positions:
        raise RuntimeError("stage knowledge-point position backfill incomplete")
    op.alter_column(
        "learning_stage_knowledge_points",
        "position",
        existing_type=sa.Integer(),
        nullable=False,
    )

    op.add_column(
        "learning_paths",
        sa.Column(
            "current_knowledge_point_source_id",
            sa.String(length=64),
            nullable=True,
        ),
    )
    op.add_column(
        "learning_paths",
        sa.Column(
            "last_position",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )
    op.alter_column(
        "learning_paths",
        "last_position",
        existing_type=sa.JSON(),
        server_default=None,
    )
    op.drop_constraint(
        "uq_learning_paths_user_id",
        "learning_paths",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_learning_paths_user_course_version_path",
        "learning_paths",
        ["user_id", "course_id", "content_version_id", "path_type"],
    )
    op.alter_column(
        "learning_events",
        "session_id",
        existing_type=sa.String(length=36),
        nullable=True,
    )


def downgrade() -> None:
    connection = op.get_bind()
    multiple_paths = connection.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM (
                SELECT user_id, course_id, content_version_id
                FROM learning_paths
                GROUP BY user_id, course_id, content_version_id
                HAVING count(*) > 1
            ) AS conflicting_paths
            """
        )
    )
    if multiple_paths:
        raise RuntimeError("multiple path types prevent safe downgrade")
    saved_positions = connection.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM learning_paths
            WHERE current_knowledge_point_source_id IS NOT NULL
               OR CAST(last_position AS TEXT) NOT IN ('{}', 'null')
            """
        )
    )
    if saved_positions:
        raise RuntimeError("learning position data prevents safe downgrade")
    sessionless_events = connection.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM learning_events
            WHERE session_id IS NULL
            """
        )
    )
    if sessionless_events:
        raise RuntimeError("sessionless learning events prevent safe downgrade")

    op.alter_column(
        "learning_events",
        "session_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )
    op.drop_constraint(
        "uq_learning_paths_user_course_version_path",
        "learning_paths",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_learning_paths_user_id",
        "learning_paths",
        ["user_id", "course_id", "content_version_id"],
    )
    op.drop_column("learning_paths", "last_position")
    op.drop_column("learning_paths", "current_knowledge_point_source_id")
    op.drop_column("learning_stage_knowledge_points", "position")
