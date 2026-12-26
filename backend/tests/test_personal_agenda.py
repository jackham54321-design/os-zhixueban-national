"""Regression cases for the personal agenda, semantic reading and dispatch."""

# ruff: noqa: RUF001
from __future__ import annotations

import json
from dataclasses import replace

import pytest
from pydantic import ValidationError
from test_ai_gateway import _qwen_settings
from test_course_agent_graph_integration import FirstSourceRetriever
from test_course_agent_service import key, response
from test_study_tools_api import ROOT, record_counts, start_assessment
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.modules.ai.qwen import route_qwen_request
from os_agent_system.modules.qa import daily, intent
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentPage, answer_purpose
from os_agent_system.modules.qa.course_agent_retrieval import RetrievalDocument
from os_agent_system.modules.qa.lesson_checks import catalog
from os_agent_system.modules.qa.tutor_evidence import QuestionCoverage


def test_across_chapters():
    now = 1797292800
    names = ["KP-01-005", "KP-01-030", "KP-02-039", "KP-03-050", "KP-04-038"]
    allowed = dict.fromkeys(names, "stage")
    plan = daily.schedule(allowed, {}, set(), set(), now)
    assert [t["point"] for t in plan["tasks"]] == [names[0], names[2], names[3]]
    tracks = {
        names[3]: dict(phase="recall", due=now - 5),
        names[1]: dict(phase="transfer", due=0),
        names[0]: dict(phase="done", last=now - 100),
    }
    plan = daily.schedule(allowed, tracks, {names[4], "blocked"}, set(), now)
    assert plan["completed"] == 1
    assert [t["point"] for t in plan["tasks"]] == [names[3], names[1]]
    tracks[names[3]] = {"phase": "retry", "last": now, "due": now + 86400}
    plan = daily.schedule(allowed, tracks, {names[4]}, set(), now)
    assert plan["next_due"] == now + 86400 and len(plan["tasks"]) == 1
    tomorrow = daily.schedule(allowed, tracks, {names[4]}, set(), now + 86400)
    assert [t["point"] for t in tomorrow["tasks"]] == [names[3], names[1], names[4]]
    assert not daily.schedule(
        allowed, {p: {"phase": "done", "last": now} for p in names}, set(), set(), now
    )["tasks"]


def test_reading_does_not_execute_or_leak(setup_agent, database, monkeypatch, client):
    svc, actor, page, gw = setup_agent
    svc.retriever = FirstSourceRetriever()
    client.app.state.course_agent_retriever = svc.retriever
    client.app.state.model_gateway = gw
    mapping = {**catalog()["anchors"], page.point_source_id: "04-038"}
    monkeypatch.setitem(catalog(), "anchors", mapping)
    before = record_counts(database)
    home = page.model_copy(update={"point_source_id": None, "stage_source_id": None})
    assert svc.policy(actor, home)["daily_plan"]["tasks"]
    assert not svc.policy(actor, page)["daily_plan"]
    assert svc.policy(actor, page)["interpret_available"]
    gw.responses = [
        replace(
            response(),
            text=json.dumps({"topics": [page.point_source_id], "need": "clear", "ask": ""}),
        )
    ]
    r = AgentAsk(page=page, message="没找到是要读盘吗", interpret_only=True)
    assert answer_purpose(r) == "global_course_qa_complex"
    body = r.model_dump()
    request_id = key()

    def post(rid):
        return client.post(ROOT + "/ask", json=body, headers={"Idempotency-Key": rid})

    result = post(request_id)
    assert result.status_code == 200
    assert result.json()["paragraphs"][0]["kind"] == "clarification"
    assert result.json()["suggestions"][0].startswith("我想问的是「快表与缺页」")
    assert post(request_id).status_code == 200 and len(gw.requests) == 1
    assert "course_evidence" not in gw.requests[0].input_text
    assert record_counts(database)[:3] == before[:3]
    start_assessment(database, actor, page)
    assert svc.policy(actor, home)["daily_plan"] is None
    assert post(key()).status_code == 403 and len(gw.requests) == 1


def test_uncertain_and_untrusted():
    topics = {"KP-04-038": "快表与缺页"}
    raw = json.dumps({"topics": ["forged"], "need": "clear", "ask": ""})
    out = json.loads(intent.clarification(raw, topics, "问题"))
    assert out["suggestions"] == [] and "forged" not in str(out)
    page = AgentPage(course_id="one")
    for args in [{"use_my_answer": True}, {"prepare_problem": True}, {"explanation": "full"}]:
        with pytest.raises(ValidationError):
            AgentAsk(page=page, interpret_only=True, message="test", **args)
    assert (
        answer_purpose(AgentAsk(page=page, message="这个究竟怎么做？还能怎么解决？"))
        == "global_course_qa_complex"
    )
    docs = [RetrievalDocument(p, p) for p in ("KP-01-005", "KP-02-040", "KP-04-019")]
    engine = QuestionCoverage(FirstSourceRetriever())
    q = "我想问的是「进程控制块、页与页框」。第一个疑问？第二个疑问？"
    assert engine.prepare(q, docs, scope=("s",), current=docs[0].key).keys == tuple(
        d.key for d in docs
    )
    assert engine.prepare(q, docs[:-1], scope=("s",), current=docs[0].key).keys == (docs[0].key,)


def test_reserved_during_allowlist_only_still_counts(database):
    from os_agent_system.core.types import utc_now
    from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
    from os_agent_system.modules.qa.course_agent_budget import reserve_site_budget
    from os_agent_system.modules.qa.course_agent_service import STATE

    now = utc_now()
    for limit in [1, 0]:
        with database.session_factory.begin() as session:
            reserve_site_budget(session, now, 450_000, limit, STATE)
    with (
        pytest.raises(CourseAgentError, match="budget_exhausted"),
        database.session_factory.begin() as session,
    ):
        reserve_site_budget(session, now, 100_001, 1, STATE)


def test_routes():
    cfg = _qwen_settings()
    cfg.global_qa_enabled = True
    for model in ("qwen4-max", "deepseek-v4.1-flash-1017"):
        cfg.global_qa_fast_model = model
        assert route_qwen_request(cfg, "global_course_memory").model_name == "qwen3.8-flash"
        assert not route_qwen_request(cfg, "global_course_qa").enable_thinking
        assert route_qwen_request(cfg, "global_course_qa_complex").enable_thinking
