"""normalize learning-stage knowledge-point scope

Revision ID: a4e19c6d2b7f
Revises: d95b71fa3418
Create Date: 2026-07-30
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision: str = "a4e19c6d2b7f"
down_revision: str | None = "d95b71fa3418"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ID_SPLITTER = re.compile(r"[,;\uFF0C\uFF1B\u3001|\s]+")


def _split_ids(value: object) -> list[str]:
    if value is None:
        return []
    return [part for part in ID_SPLITTER.split(str(value).strip()) if part]


def upgrade() -> None:
    op.create_table(
        "learning_stage_knowledge_points",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("content_version_id", sa.String(length=36), nullable=False),
        sa.Column("stage_id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_point_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["content_version_id"],
            ["content_versions.id"],
            name=op.f(
                "fk_learning_stage_knowledge_points_content_version_id_content_versions"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_point_id"],
            ["knowledge_points.id"],
            name=op.f(
                "fk_learning_stage_knowledge_points_knowledge_point_id_knowledge_points"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["stage_id"],
            ["learning_stages.id"],
            name=op.f(
                "fk_learning_stage_knowledge_points_stage_id_learning_stages"
            ),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_learning_stage_knowledge_points"),
        ),
        sa.UniqueConstraint(
            "stage_id",
            "knowledge_point_id",
            name=op.f(
                "uq_learning_stage_knowledge_points_stage_id"
            ),
        ),
    )
    op.create_index(
        op.f("ix_learning_stage_knowledge_points_content_version_id"),
        "learning_stage_knowledge_points",
        ["content_version_id"],
        unique=False,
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
    link_rows: list[dict[str, str]] = []
    knowledge_lookup = sa.text(
        """
        SELECT id
        FROM knowledge_points
        WHERE content_version_id = :content_version_id
          AND source_id = :source_id
        """
    )
    for row in stage_rows:
        payload = row["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        for source_id in _split_ids(payload.get("知识点ID清单")):
            knowledge_point_id = connection.execute(
                knowledge_lookup,
                {
                    "content_version_id": row["content_version_id"],
                    "source_id": source_id,
                },
            ).scalar_one()
            link_rows.append(
                {
                    "id": str(uuid4()),
                    "content_version_id": str(row["content_version_id"]),
                    "stage_id": str(row["stage_id"]),
                    "knowledge_point_id": str(knowledge_point_id),
                }
            )
    if link_rows:
        stage_scope_table = sa.table(
            "learning_stage_knowledge_points",
            sa.column("id", sa.String),
            sa.column("content_version_id", sa.String),
            sa.column("stage_id", sa.String),
            sa.column("knowledge_point_id", sa.String),
        )
        op.bulk_insert(stage_scope_table, link_rows)


def downgrade() -> None:
    op.drop_index(
        op.f("ix_learning_stage_knowledge_points_content_version_id"),
        table_name="learning_stage_knowledge_points",
    )
    op.drop_table("learning_stage_knowledge_points")
