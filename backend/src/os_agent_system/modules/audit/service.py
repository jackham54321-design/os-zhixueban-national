from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from os_agent_system.modules.audit.models import AuditEvent


def record_audit_event(
    db: Session,
    request: Request,
    *,
    actor_user_id: str | None,
    action: str,
    outcome: str,
    resource_type: str,
    resource_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        actor_user_id=actor_user_id,
        action=action,
        outcome=outcome,
        resource_type=resource_type,
        resource_id=resource_id,
        request_id=str(request.state.request_id),
        details=details or {},
    )
    db.add(event)
    return event
