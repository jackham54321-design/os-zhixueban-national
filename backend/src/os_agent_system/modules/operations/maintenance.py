from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from os_agent_system.core.config import get_settings, privileged_database_url
from os_agent_system.core.database import Database
from os_agent_system.core.types import new_id
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.identity.models import RateLimitWindow

RATE_LIMIT_RETENTION_HOURS = 48
ROUTINE_AUDIT_RETENTION_DAYS = 180
CONTROL_AUDIT_RETENTION_DAYS = 730
ROUTINE_AUDIT_ACTIONS = ("http_access_denied",)


def _row_count(result: Any) -> int:
    if not isinstance(result, CursorResult):
        raise RuntimeError("maintenance delete did not return a row count")
    return int(result.rowcount or 0)


def _delete_rate_limit_batch(
    session: Session,
    *,
    cutoff: datetime,
    batch_size: int,
) -> int:
    identifiers = list(
        session.scalars(
            select(RateLimitWindow.id)
            .where(RateLimitWindow.window_started_at < cutoff)
            .order_by(RateLimitWindow.window_started_at, RateLimitWindow.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
    )
    if not identifiers:
        return 0
    return _row_count(
        session.execute(
            delete(RateLimitWindow).where(RateLimitWindow.id.in_(identifiers))
        )
    )


def _delete_audit_batch(
    session: Session,
    *,
    routine_cutoff: datetime,
    control_cutoff: datetime,
    batch_size: int,
) -> int:
    identifiers = list(
        session.scalars(
            select(AuditEvent.id)
            .where(
                (
                    AuditEvent.action.in_(ROUTINE_AUDIT_ACTIONS)
                    & (AuditEvent.created_at < routine_cutoff)
                )
                | (
                    AuditEvent.action.not_in(
                        (*ROUTINE_AUDIT_ACTIONS, "content.teacher_approved")
                    )
                    & (AuditEvent.created_at < control_cutoff)
                )
            )
            .order_by(AuditEvent.created_at, AuditEvent.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
    )
    if not identifiers:
        return 0
    return _row_count(
        session.execute(delete(AuditEvent).where(AuditEvent.id.in_(identifiers)))
    )


def cleanup_operational_records(
    session: Session,
    *,
    now: datetime | None = None,
    batch_size: int = 5_000,
) -> dict[str, Any]:
    if not 1 <= batch_size <= 50_000:
        raise ValueError("maintenance batch size must be between 1 and 50000")
    checked_at = (now or datetime.now(UTC)).astimezone(UTC)
    rate_deleted = _delete_rate_limit_batch(
        session,
        cutoff=checked_at - timedelta(hours=RATE_LIMIT_RETENTION_HOURS),
        batch_size=batch_size,
    )
    audit_deleted = _delete_audit_batch(
        session,
        routine_cutoff=checked_at
        - timedelta(days=ROUTINE_AUDIT_RETENTION_DAYS),
        control_cutoff=checked_at
        - timedelta(days=CONTROL_AUDIT_RETENTION_DAYS),
        batch_size=batch_size,
    )
    receipt = {
        "schema_version": 1,
        "status": "completed",
        "checked_at": checked_at.isoformat(),
        "retention": {
            "rate_limit_hours": RATE_LIMIT_RETENTION_HOURS,
            "routine_audit_days": ROUTINE_AUDIT_RETENTION_DAYS,
            "control_audit_days": CONTROL_AUDIT_RETENTION_DAYS,
        },
        "deleted": {
            "rate_limit_windows": rate_deleted,
            "audit_events": audit_deleted,
        },
        "batch_size": batch_size,
        "more_work_possible": (
            rate_deleted == batch_size or audit_deleted == batch_size
        ),
    }
    session.add(
        AuditEvent(
            actor_user_id=None,
            action="maintenance.cleanup",
            outcome="success",
            resource_type="operational_retention",
            resource_id=None,
            request_id=new_id(),
            details={
                "rate_limit_windows_deleted": rate_deleted,
                "audit_events_deleted": audit_deleted,
                "batch_size": batch_size,
            },
        )
    )
    session.flush()
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(prog="os-agent-maintenance")
    parser.add_argument(
        "command",
        choices=("cleanup-operational-records",),
    )
    parser.add_argument("--batch-size", type=int, default=5_000)
    arguments = parser.parse_args()
    settings = get_settings()
    database = Database(privileged_database_url(settings, "maintenance"))
    try:
        with database.session_factory.begin() as session:
            receipt = cleanup_operational_records(
                session,
                batch_size=arguments.batch_size,
            )
    except Exception as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error_type": type(error).__name__,
                },
                sort_keys=True,
            )
        )
        sys.exit(2)
    finally:
        database.engine.dispose()
    print(json.dumps(receipt, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
