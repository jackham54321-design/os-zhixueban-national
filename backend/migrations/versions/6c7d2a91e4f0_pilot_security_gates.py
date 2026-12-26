"""add pilot authentication, consent, audit, and rate-limit gates

Revision ID: 6c7d2a91e4f0
Revises: a4e19c6d2b7f
Create Date: 2026-07-30
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6c7d2a91e4f0"
down_revision: str | None = "a4e19c6d2b7f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "access_tokens",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("token_digest", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_access_tokens_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_tokens")),
        sa.UniqueConstraint(
            "token_digest",
            name=op.f("uq_access_tokens_token_digest"),
        ),
    )
    op.create_index(
        op.f("ix_access_tokens_user_id"),
        "access_tokens",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("resource_type", sa.String(length=80), nullable=False),
        sa.Column("resource_id", sa.String(length=120), nullable=True),
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_audit_events_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        op.f("ix_audit_events_action"),
        "audit_events",
        ["action"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_events_actor_user_id"),
        "audit_events",
        ["actor_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_events_request_id"),
        "audit_events",
        ["request_id"],
        unique=False,
    )

    op.create_table(
        "data_deletion_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("requested_via", sa.String(length=40), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_deletion_requests")),
    )
    op.create_index(
        op.f("ix_data_deletion_requests_user_id"),
        "data_deletion_requests",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "pilot_consent_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("consent_version", sa.String(length=80), nullable=False),
        sa.Column("policy_sha256", sa.String(length=64), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("adult_confirmed", sa.Boolean(), nullable=False),
        sa.Column("evidence_digest", sa.String(length=64), nullable=True),
        sa.Column("recorded_via", sa.String(length=40), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_pilot_consent_events_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pilot_consent_events")),
    )
    op.create_index(
        op.f("ix_pilot_consent_events_consent_version"),
        "pilot_consent_events",
        ["consent_version"],
        unique=False,
    )
    op.create_index(
        op.f("ix_pilot_consent_events_user_id"),
        "pilot_consent_events",
        ["user_id"],
        unique=False,
    )

    op.create_table(
        "rate_limit_windows",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("subject_id", sa.String(length=36), nullable=False),
        sa.Column("scope", sa.String(length=80), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rate_limit_windows")),
        sa.UniqueConstraint(
            "subject_id",
            "scope",
            "window_started_at",
            name=op.f("uq_rate_limit_windows_subject_id"),
        ),
    )
    op.create_index(
        op.f("ix_rate_limit_windows_subject_id"),
        "rate_limit_windows",
        ["subject_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_rate_limit_windows_subject_id"),
        table_name="rate_limit_windows",
    )
    op.drop_table("rate_limit_windows")

    op.drop_index(
        op.f("ix_pilot_consent_events_user_id"),
        table_name="pilot_consent_events",
    )
    op.drop_index(
        op.f("ix_pilot_consent_events_consent_version"),
        table_name="pilot_consent_events",
    )
    op.drop_table("pilot_consent_events")

    op.drop_index(
        op.f("ix_data_deletion_requests_user_id"),
        table_name="data_deletion_requests",
    )
    op.drop_table("data_deletion_requests")

    op.drop_index(
        op.f("ix_audit_events_request_id"),
        table_name="audit_events",
    )
    op.drop_index(
        op.f("ix_audit_events_actor_user_id"),
        table_name="audit_events",
    )
    op.drop_index(
        op.f("ix_audit_events_action"),
        table_name="audit_events",
    )
    op.drop_table("audit_events")

    op.drop_index(
        op.f("ix_access_tokens_user_id"),
        table_name="access_tokens",
    )
    op.drop_table("access_tokens")
