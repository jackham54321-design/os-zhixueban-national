"""The account withdrawal gate must release on both commit and rollback."""

import pytest
from test_course_agent_service import setup_agent as setup_agent

from os_agent_system.modules.pilot.api import _guard_agent_dispatch_until_transaction_end
from os_agent_system.modules.qa.agent_request_lock import AgentRequestLocks, AgentWorkUnavailable


@pytest.mark.parametrize("outcome", ["commit", "rollback"])
def test_account_gate_tracks_the_outer_database_transaction(setup_agent, database, outcome):
    service, actor, _page, _gateway = setup_agent
    journal = service._journal()
    locks = AgentRequestLocks(journal.path.parent)
    owner = journal.owner_key(actor.user_id)
    with database.session_factory() as session:
        session.begin()
        _guard_agent_dispatch_until_transaction_end(session, actor, service.settings)
        with pytest.raises(AgentWorkUnavailable, match="dispatch_busy"):
            locks.acquire_dispatch(owner, timeout=0.05)
        getattr(session, outcome)()
        lease = locks.acquire_dispatch(owner, timeout=0.05)
        lease.release()
