"""Shared UTC-day cost reservation, committed with the personal agent state."""

from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.identity.models import RateLimitWindow
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError


def reserve_site_budget(
    session: Session, now: datetime, estimate: int, limit_yuan: int, state_purpose: str
) -> None:
    # The generic counter retains windows for 48 hours. This key is never a user ID.
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    key = dict(subject_id="course-agent-site", scope="qa.micro_yuan", window_started_at=midnight)
    dialect = session.get_bind().dialect.name
    if dialect not in ("postgresql", "sqlite") or estimate <= 0 or limit_yuan < 0:
        raise CourseAgentError("global_qa_temporarily_unavailable", 503)
    insert = pg_insert if dialect == "postgresql" else sqlite_insert
    created = session.scalar(
        insert(RateLimitWindow)
        .values(**key, request_count=0)
        .on_conflict_do_nothing(index_elements=list(key))
        .returning(RateLimitWindow.id)
    )
    if created is not None:
        # Include reservations from before a mid-day rollout. Only the creator
        # seeds the counter, before the row can be seen by competing transactions.
        data = AiInteraction.structured_output
        carried = session.scalar(
            select(func.sum(data["reserved_micro_yuan"].as_integer())).where(
                AiInteraction.purpose == state_purpose,
                data["budget_day"].as_string() == midnight.date().isoformat(),
            )
        )
        estimate += int(carried or 0)
    counter = RateLimitWindow.request_count
    # A zero setting disables general student access. Existing allowlisted
    # reservations remain counted, bounded by the storage column's capacity.
    ceiling = limit_yuan * 1_000_000 if limit_yuan else 2_147_483_647
    accepted = session.scalar(
        update(RateLimitWindow)
        .filter_by(**key)
        .where(counter >= 0, counter <= ceiling - estimate)
        .values(request_count=counter + estimate)
        .returning(counter)
        .execution_options(synchronize_session=False)
    )
    if accepted is None:
        raise CourseAgentError("global_qa_budget_exhausted", 429)
