from datetime import timedelta

from test_study_tools_api import ROOT, record_counts, start_assessment
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.core.types import utc_now
from os_agent_system.modules.qa import course_agent_service as service_module
from os_agent_system.modules.qa import work_plan
from os_agent_system.modules.qa.lesson_checks import catalog


def test_device_sync_time_scope_and_forget(setup_agent, database, client, monkeypatch):
    service, actor, page, _ = setup_agent
    now = utc_now()
    monkeypatch.setattr(service_module, "utc_now", lambda: now)
    monkeypatch.setitem(catalog()["anchors"], page.point_source_id, "03-007")
    home = page.model_copy(update={"point_source_id": None, "stage_source_id": None})
    before = record_counts(database)

    def post(key, action, remember=True, skill="SRTF"):
        return client.post(
            ROOT + "/memories/work-review",
            json={
                "page": page.model_dump(),
                "skill": skill,
                "key": key,
                "remember": remember,
                "action": action,
            },
        )

    key = service.policy(actor, home)["work_plan"]["keys"]["SRTF"]
    assert post(key, "start", False).status_code == 422
    assert post(key, "start", skill="unknown").status_code == 404
    res = post(key, "start")
    assert res.status_code == 200, res.text
    assert post(key, "start").status_code == 409
    plan = service.policy(actor, home)["work_plan"]
    assert plan == res.json()["work_plan"]
    assert plan["items"][0]["ready"] is False
    k = plan["keys"]["SRTF"]
    assert post(k, "pass").status_code == 409
    assert not service.policy(actor, home.model_copy(update={"formal_assessment": True}))[
        "work_plan"
    ]
    now += timedelta(days=1)
    ready = service.policy(actor, home)
    assert ready["work_plan"]["items"][0]["ready"]
    assert "review=SRTF" in ready["daily_plan"]["tasks"][0]["url"]
    changed = post(k, "pass").json()["work_plan"]
    assert post(k, "again").status_code == 409
    assert changed["items"][0]["due"] == (int(now.timestamp()) + 3 * 86400) * 1000
    assert service.policy(actor, home)["daily_plan"]["completed"] == 1
    now += timedelta(days=3)
    retry = post(changed["keys"]["SRTF"], "again").json()["work_plan"]
    assert retry["items"][0]["stage"] == 0
    stopped = post(retry["keys"]["SRTF"], "cancel").json()["work_plan"]
    assert not stopped["items"]
    row = service.memories(actor, home)["items"][0]
    assert row["kind"] == "work_review"
    service.change_memory(actor, home, row["id"], None)
    assert not service.memories(actor, home)["items"]
    assert post(stopped["keys"]["SRTF"], "start").status_code == 409
    fresh = service.policy(actor, home)["work_plan"]["keys"]["SRTF"]
    assert post(fresh, "start").status_code == 200
    assert before[:3] == record_counts(database)[:3]
    start_assessment(database, actor, page)
    assert post(fresh, "start").status_code == 403
    assert service.policy(actor, home)["work_plan"] is None


def test_review_rotation_and_finite_stop():
    now = 1800000000
    rows = [work_plan.advance(skill, {}, "start", now) for skill in ["SJF", "SRTF", "PV", "LOOK"]]
    agenda = {}
    work_plan.combine(agenda, rows, "c", "beginner", now + 86400)
    assert [t["url"].split("=")[-1] for t in agenda["tasks"]] == ["LOOK", "PV", "SJF"]
    state = rows[0]
    for days in (1, 3, 7):
        now += days * 86400
        assert state["due"] == now
        state = work_plan.advance("SJF", state, "pass", now)
    assert state["due"] is None
