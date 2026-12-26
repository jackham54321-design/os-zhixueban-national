from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.identity.models import RateLimitWindow
from os_agent_system.modules.operations.maintenance import (
    cleanup_operational_records,
)


def test_operational_cleanup_applies_bounded_retention(
    database: Database,
) -> None:
    now = datetime(2026, 7, 30, 12, 0, tzinfo=UTC)
    with database.session_factory.begin() as session:
        session.add_all(
            [
                RateLimitWindow(
                    subject_id="old",
                    scope="learning",
                    window_started_at=now - timedelta(hours=49),
                    request_count=1,
                ),
                RateLimitWindow(
                    subject_id="current",
                    scope="learning",
                    window_started_at=now - timedelta(hours=47),
                    request_count=1,
                ),
                AuditEvent(
                    action="http_access_denied",
                    outcome="401",
                    resource_type="http_route",
                    resource_id="/api",
                    request_id="routine-old",
                    details={},
                    created_at=now - timedelta(days=181),
                ),
                AuditEvent(
                    action="content.publish",
                    outcome="success",
                    resource_type="content_version",
                    resource_id="version",
                    request_id="control-current",
                    details={},
                    created_at=now - timedelta(days=181),
                ),
                AuditEvent(
                    action="content.teacher_approved",
                    outcome="success",
                    resource_type="content_version",
                    resource_id="approved-version",
                    request_id="approval-old",
                    details={"approval_file_sha256": "a" * 64},
                    created_at=now - timedelta(days=731),
                ),
                AuditEvent(
                    action="content.rollback",
                    outcome="success",
                    resource_type="content_version",
                    resource_id="version",
                    request_id="control-old",
                    details={},
                    created_at=now - timedelta(days=731),
                ),
            ]
        )

    with database.session_factory.begin() as session:
        receipt = cleanup_operational_records(session, now=now, batch_size=50)

    with database.session_factory() as session:
        rate_subjects = set(
            session.scalars(select(RateLimitWindow.subject_id))
        )
        requests = set(session.scalars(select(AuditEvent.request_id)))
        cleanup_events = int(
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "maintenance.cleanup")
            )
            or 0
        )

    assert receipt["deleted"] == {
        "rate_limit_windows": 1,
        "audit_events": 2,
    }
    assert rate_subjects == {"current"}
    assert requests >= {"control-current", "approval-old"}
    assert "routine-old" not in requests
    assert "control-old" not in requests
    assert cleanup_events == 1
