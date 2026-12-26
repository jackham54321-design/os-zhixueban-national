import json

import pytest

from os_agent_system.modules.operations import withdrawal_alert as alert


def test_retries_same_notice_and_does_not_skip_new_events(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    first = {"__CURSOR": "s=a", "MESSAGE": alert.UNKNOWN_COMMIT}
    second = {"__CURSOR": "s=b", "MESSAGE": alert.UNKNOWN_APPEND}
    monkeypatch.setattr(alert, "check_ledger", lambda _: False)
    events = [first]

    def read(_unit, cursor, _since):
        return [event for event in events if event["__CURSOR"] != cursor][-1:]

    monkeypatch.setattr(alert, "read_events", read)
    deliveries = []

    def failed(notice):
        deliveries.append(notice)
        raise TimeoutError

    with pytest.raises(TimeoutError):
        alert.poll(path, "os-agent-api.service", 8010, 1, failed)
    assert json.loads(path.read_text())["pending"]["code"] == deliveries[0].code
    assert deliveries[0].commit_unknown == 1 and deliveries[0].ledger_unready
    events.append(second)
    alert.poll(path, "os-agent-api.service", 8010, 1, deliveries.append)
    assert deliveries[0] == deliveries[1]
    alert.poll(path, "os-agent-api.service", 8010, 1, deliveries.append)
    assert deliveries[2].append_unknown == 1 and not deliveries[2].ledger_unready
    assert deliveries[2].code != deliveries[1].code


def test_lost_cursor_reports_once_and_readiness_can_recover(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    monkeypatch.setattr(alert, "check_ledger", lambda _: True)
    events = [{"__CURSOR": "s=a", "MESSAGE": f"untrusted log says {alert.UNKNOWN_COMMIT}"}]

    def read(_unit, cursor, _since):
        if cursor:
            raise ValueError("unverified cursor")
        return events

    monkeypatch.setattr(alert, "read_events", read)
    deliveries = []
    assert alert.poll(path, "os-agent-api.service", 8010, 1, deliveries.append) is None
    notice = alert.poll(path, "os-agent-api.service", 8010, 1, deliveries.append)
    assert notice.journal_unverified and notice.commit_unknown == 0
    assert alert.poll(path, "os-agent-api.service", 8010, 1, deliveries.append) is None
    assert json.loads(path.read_text())["cursor"] == "s=a"
    assert deliveries == [notice]


def test_ledger_recovers_and_new_incident_has_new_id(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    readiness = iter((False, False, True, False))
    monkeypatch.setattr(alert, "check_ledger", lambda _: next(readiness))
    monkeypatch.setattr(alert, "read_events", lambda *_: [])
    deliveries = []
    for _ in range(4):
        alert.poll(path, "os-agent-api.service", 8010, 1, deliveries.append)
    assert len(deliveries) == 2 and deliveries[0].code != deliveries[1].code
