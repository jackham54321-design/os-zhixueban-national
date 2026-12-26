"""persist required-review knowledge points on stage blueprints

Revision ID: e1b3d5f7a9c2
Revises: d8f0a2c4e6b8
Create Date: 2026-09-01
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op

revision: str = "e1b3d5f7a9c2"
down_revision: str | None = "d8f0a2c4e6b8"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "stage_blueprints",
        sa.Column(
            "review_knowledge_point_source_ids",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )


def downgrade() -> None:
    bind = op.get_bind()
    raw_values = bind.scalars(
        sa.text(
            "SELECT review_knowledge_point_source_ids FROM stage_blueprints"
        )
    )
    for raw_value in raw_values:
        value = raw_value
        if isinstance(raw_value, str):
            try:
                value = json.loads(raw_value)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    "stage_blueprint_review_scope_downgrade_unsafe"
                ) from error
        if not isinstance(value, list) or value:
            raise RuntimeError("stage_blueprint_review_scope_downgrade_unsafe")
    op.drop_column("stage_blueprints", "review_knowledge_point_source_ids")
