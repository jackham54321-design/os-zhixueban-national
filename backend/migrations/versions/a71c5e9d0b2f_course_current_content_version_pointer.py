"""separate the course current-version pointer from published readability

Revision ID: a71c5e9d0b2f
Revises: f0a2c4e6b8d1
Create Date: 2026-08-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a71c5e9d0b2f"
down_revision: str | None = "f0a2c4e6b8d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("courses") as batch:
        batch.add_column(
            sa.Column("current_content_version_id", sa.String(length=36), nullable=True)
        )
        batch.create_foreign_key(
            "fk_courses_current_content_version_id_content_versions",
            "content_versions",
            ["current_content_version_id"],
            ["id"],
            ondelete="RESTRICT",
        )

    connection = op.get_bind()
    courses = sa.table(
        "courses",
        sa.column("id", sa.String(length=36)),
        sa.column("current_content_version_id", sa.String(length=36)),
    )
    versions = sa.table(
        "content_versions",
        sa.column("id", sa.String(length=36)),
        sa.column("status", sa.String(length=32)),
        sa.column("published_at", sa.DateTime(timezone=True)),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    published_id = connection.execute(
        sa.select(versions.c.id)
        .where(versions.c.status == "published")
        .order_by(versions.c.published_at.desc(), versions.c.created_at.desc(), versions.c.id)
        .limit(1)
    ).scalar_one_or_none()
    if published_id is not None:
        connection.execute(
            sa.update(courses).values(current_content_version_id=published_id)
        )

    op.drop_index("uq_content_versions_single_published", table_name="content_versions")


def downgrade() -> None:
    connection = op.get_bind()
    versions = sa.table(
        "content_versions",
        sa.column("status", sa.String(length=32)),
    )
    published_count = connection.execute(
        sa.select(sa.func.count())
        .select_from(versions)
        .where(versions.c.status == "published")
    ).scalar_one()
    if published_count > 1:
        raise RuntimeError(
            "multiple published content versions prevent safe downgrade"
        )

    with op.batch_alter_table("courses") as batch:
        batch.drop_constraint(
            "fk_courses_current_content_version_id_content_versions",
            type_="foreignkey",
        )
        batch.drop_column("current_content_version_id")

    op.create_index(
        "uq_content_versions_single_published",
        "content_versions",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'published'"),
        sqlite_where=sa.text("status = 'published'"),
    )
