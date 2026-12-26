"""Learning access without recording a consent the student never gave."""
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.core.config import Settings
from os_agent_system.modules.pilot.models import PilotConsentEvent, subject_tombstone_sha256


class WithdrawalCheckUnavailable(RuntimeError):
    pass


def journal_withdrawn_users(settings: Settings, user_ids: Iterable[str]) -> set[str]:
    users = {subject_tombstone_sha256(user): user for user in user_ids}
    if not users:
        return set()
    path = settings.pilot_withdrawal_journal_file
    key = settings.pilot_withdrawal_journal_key_file
    if path is None or key is None:
        if settings.environment == "production" or path is not None or key is not None:
            raise WithdrawalCheckUnavailable("withdrawal_journal_not_configured")
        return set()
    from os_agent_system.modules.pilot.withdrawal_journal import (
        WithdrawalJournal,
        WithdrawalJournalError,
    )

    journal = WithdrawalJournal(path, key)
    try:
        records = journal.current_records()
    except WithdrawalJournalError as error:
        raise WithdrawalCheckUnavailable("withdrawal_journal_unavailable") from error
    return {users[row.subject_sha256] for row in records if row.subject_sha256 in users}


def account_has_withdrawn(db: Session, settings: Settings, user_id: str) -> bool:
    latest = db.scalar(
        select(PilotConsentEvent.decision).where(PilotConsentEvent.user_id == user_id)
        .order_by(PilotConsentEvent.occurred_at.desc(), PilotConsentEvent.id.desc()).limit(1)
    )
    return latest == "withdrawn" or bool(journal_withdrawn_users(settings, [user_id]))
