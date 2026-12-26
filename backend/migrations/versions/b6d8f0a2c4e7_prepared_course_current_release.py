"""Add prepared, single-use course-current release authorizations.

Revision ID: b6d8f0a2c4e7
Revises: b6d8e2f4a901
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6d8f0a2c4e7"
down_revision: str | None = "b6d8e2f4a901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "release_prepared_authorizations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("operation", sa.String(length=48), nullable=False),
        sa.Column("release_id", sa.String(length=120), nullable=False),
        sa.Column("course_id", sa.String(length=36), nullable=False),
        sa.Column("expected_pointer_version_id", sa.String(length=36), nullable=True),
        sa.Column("expected_active_binding_id", sa.String(length=36), nullable=True),
        sa.Column("expected_draft_binding_id", sa.String(length=36), nullable=True),
        sa.Column("source_content_version_id", sa.String(length=36), nullable=True),
        sa.Column("target_content_version_id", sa.String(length=36), nullable=True),
        sa.Column("workbook_sha256", sa.String(length=64), nullable=False),
        sa.Column("assets_sha256", sa.String(length=64), nullable=False),
        sa.Column("materialization_sha256", sa.String(length=64), nullable=False),
        sa.Column("approval_sha256", sa.String(length=64), nullable=True),
        sa.Column("authorization_sha256", sa.String(length=64), nullable=True),
        sa.Column("target_receipt_sha256", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paired_prepared_id", sa.String(length=36), nullable=True),
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column("execute_request_id", sa.String(length=36), nullable=True),
        sa.Column("cancel_request_id", sa.String(length=36), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("publisher_user_id", sa.String(length=36), nullable=True),
        sa.Column("approved_by", sa.String(length=120), nullable=True),
        sa.Column("armed_binding_id", sa.String(length=36), nullable=True),
        sa.Column("receipt_json", sa.Text(), nullable=False),
        sa.Column("receipt_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("armed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "operation IN ('enter_course_current_review', 'publish_course_current', "
            "'disable_course_current', 'restore_course_current', 'rollback_course_current')",
            name="ck_release_prepared_authorizations_operation",
        ),
        sa.CheckConstraint(
            "state IN ('prepared', 'armed', 'consumed', 'cancelled')",
            name="ck_release_prepared_authorizations_state",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name="fk_release_prepared_authorizations_course",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["expected_pointer_version_id"],
            ["content_versions.id"],
            name="fk_release_prepared_authorizations_pointer_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["expected_active_binding_id"],
            ["course_path_content_bindings.id"],
            name="fk_release_prepared_authorizations_active_binding",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["expected_draft_binding_id"],
            ["course_path_content_bindings.id"],
            name="fk_release_prepared_authorizations_draft_binding",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_content_version_id"],
            ["content_versions.id"],
            name="fk_release_prepared_authorizations_source_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_content_version_id"],
            ["content_versions.id"],
            name="fk_release_prepared_authorizations_target_version",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["paired_prepared_id"],
            ["release_prepared_authorizations.id"],
            name="fk_release_prepared_authorizations_pair",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["publisher_user_id"],
            ["users.id"],
            name="fk_release_prepared_authorizations_publisher",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["armed_binding_id"],
            ["course_path_content_bindings.id"],
            name="fk_release_prepared_authorizations_armed_binding",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_release_prepared_authorizations"),
        sa.UniqueConstraint("release_id", name="uq_release_prepared_authorizations_release_id"),
        sa.UniqueConstraint(
            "cancel_request_id", name="uq_release_prepared_authorizations_cancel_request_id"
        ),
        sa.UniqueConstraint("request_id", name="uq_release_prepared_authorizations_request_id"),
        sa.UniqueConstraint(
            "execute_request_id",
            name="uq_release_prepared_authorizations_execute_request_id",
        ),
    )
    for name, columns in (
        ("ix_release_prepared_authorizations_course_id", ["course_id"]),
        ("ix_release_prepared_authorizations_release_id", ["release_id"]),
        ("ix_release_prepared_authorizations_paired_prepared_id", ["paired_prepared_id"]),
        ("ix_release_prepared_authorizations_armed_binding_id", ["armed_binding_id"]),
    ):
        op.create_index(name, "release_prepared_authorizations", columns)
    op.create_index(
        "uq_release_prepared_authorizations_pair",
        "release_prepared_authorizations",
        ["paired_prepared_id"],
        unique=True,
        postgresql_where=sa.text("paired_prepared_id IS NOT NULL"),
        sqlite_where=sa.text("paired_prepared_id IS NOT NULL"),
    )
    op.create_index(
        "uq_release_prepared_authorizations_authorization_sha256",
        "release_prepared_authorizations",
        ["authorization_sha256"],
        unique=True,
        postgresql_where=sa.text("authorization_sha256 IS NOT NULL"),
        sqlite_where=sa.text("authorization_sha256 IS NOT NULL"),
    )

    with op.batch_alter_table("release_consumptions") as batch:
        batch.add_column(
            sa.Column("prepared_authorization_id", sa.String(length=36), nullable=True)
        )
        batch.create_foreign_key(
            "fk_release_consumptions_prepared_authorization",
            "release_prepared_authorizations",
            ["prepared_authorization_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch.create_index(
            "ix_release_consumptions_prepared_authorization_id",
            ["prepared_authorization_id"],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT count(*) FROM release_prepared_authorizations")).scalar_one():
        raise RuntimeError("prepared_course_current_downgrade_unsafe")
    with op.batch_alter_table("release_consumptions") as batch:
        batch.drop_index("ix_release_consumptions_prepared_authorization_id")
        batch.drop_constraint("fk_release_consumptions_prepared_authorization", type_="foreignkey")
        batch.drop_column("prepared_authorization_id")
    for name in (
        "uq_release_prepared_authorizations_authorization_sha256",
        "uq_release_prepared_authorizations_pair",
        "ix_release_prepared_authorizations_armed_binding_id",
        "ix_release_prepared_authorizations_paired_prepared_id",
        "ix_release_prepared_authorizations_release_id",
        "ix_release_prepared_authorizations_course_id",
    ):
        op.drop_index(name, table_name="release_prepared_authorizations")
    op.drop_table("release_prepared_authorizations")
