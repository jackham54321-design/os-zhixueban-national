"""normalize legacy runtime content review statuses

Revision ID: f0a2c4e6b8d1
Revises: e7b4c9d2a610
Create Date: 2026-08-10
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.importer import (
    normalize_existing_runtime_review_statuses,
)
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import ContentVersion

revision: str = "f0a2c4e6b8d1"
down_revision: str | None = "e7b4c9d2a610"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    session = Session(bind=op.get_bind(), expire_on_commit=False)
    versions = list(
        session.scalars(
            select(ContentVersion).where(
                ContentVersion.status.in_(("staging", "approved", "published"))
            )
        )
    )
    for version in versions:
        normalize_existing_runtime_review_statuses(session, version.id)
    session.flush()
    for version in versions:
        version.materialization_sha256 = content_materialization_sha256(
            session,
            version.id,
        )
    session.flush()


def downgrade() -> None:
    # The original workbook phrases remain in staging rows. Runtime consumers
    # must keep using the stable enum values after a schema downgrade.
    pass
