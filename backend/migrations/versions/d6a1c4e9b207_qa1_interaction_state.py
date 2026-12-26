"""add durable state for grounded knowledge-point QA

Revision ID: d6a1c4e9b207
Revises: c9f4d2a7e801
Create Date: 2026-08-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d6a1c4e9b207"
down_revision: str | None = "c9f4d2a7e801"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_interactions",
        sa.Column("client_request_id", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "ai_interactions",
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "ai_interactions",
        sa.Column(
            "knowledge_point_source_id",
            sa.String(length=64),
            nullable=True,
        ),
    )
    op.add_column(
        "ai_interactions",
        sa.Column("processing_status", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "ai_interactions",
        sa.Column("result_type", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "ai_interactions",
        sa.Column(
            "attempt_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column(
        "ai_interactions",
        sa.Column(
            "processing_started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "ai_interactions",
        sa.Column(
            "provider_request_ids",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    op.add_column(
        "ai_interactions",
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.alter_column(
        "ai_interactions",
        "attempt_count",
        existing_type=sa.Integer(),
        server_default=None,
    )
    op.alter_column(
        "ai_interactions",
        "provider_request_ids",
        existing_type=sa.JSON(),
        server_default=None,
    )
    op.create_unique_constraint(
        "uq_ai_interactions_user_client_request",
        "ai_interactions",
        ["user_id", "client_request_id"],
    )

    op.add_column(
        "ai_citations",
        sa.Column("evidence_id", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "ai_citations",
        sa.Column("label", sa.String(length=160), nullable=True),
    )
    op.create_unique_constraint(
        "uq_ai_citations_interaction_evidence",
        "ai_citations",
        ["interaction_id", "evidence_id"],
    )


def downgrade() -> None:
    connection = op.get_bind()
    qa_interactions = connection.scalar(
        sa.text(
            """
            SELECT count(*)
            FROM ai_interactions
            WHERE client_request_id IS NOT NULL
            """
        )
    )
    if qa_interactions:
        raise RuntimeError("qa interaction data prevents safe downgrade")

    op.drop_constraint(
        "uq_ai_citations_interaction_evidence",
        "ai_citations",
        type_="unique",
    )
    op.drop_column("ai_citations", "label")
    op.drop_column("ai_citations", "evidence_id")

    op.drop_constraint(
        "uq_ai_interactions_user_client_request",
        "ai_interactions",
        type_="unique",
    )
    op.drop_column("ai_interactions", "updated_at")
    op.drop_column("ai_interactions", "provider_request_ids")
    op.drop_column("ai_interactions", "processing_started_at")
    op.drop_column("ai_interactions", "attempt_count")
    op.drop_column("ai_interactions", "result_type")
    op.drop_column("ai_interactions", "processing_status")
    op.drop_column("ai_interactions", "knowledge_point_source_id")
    op.drop_column("ai_interactions", "request_fingerprint")
    op.drop_column("ai_interactions", "client_request_id")
