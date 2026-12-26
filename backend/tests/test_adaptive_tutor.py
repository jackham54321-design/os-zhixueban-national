# ruff: noqa: RUF001
from __future__ import annotations

import json
from datetime import timedelta
from itertools import permutations

import pytest
from sqlalchemy import select
from test_course_agent_service import key
from test_mentor import payload
from test_study_tools_api import ROOT, record_counts, start_assessment
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.gateway import ModelResponse
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.learning.models import LearningEvent
from os_agent_system.modules.qa import course_agent_service as module
from os_agent_system.modules.qa.course_agent_context import AgentContext
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentPage, ImageAsk
from os_agent_system.modules.qa.course_agent_retrieval import (
    RetrievalDocument,
    verify_prepared_selection,
)
from os_agent_system.modules.qa.lesson_checks import catalog, lesson_check
from os_agent_system.modules.qa.tutor_reasoning import ConceptRetriever, contrast
from os_agent_system.modules.qa.worksheet import Worksheet, diagnose, unpack_scan

PAGING = dict(
    address="7169", size="2", unit="KB", table="0:8;1:2;2:9;3:7;4:5", work="3 1025 7 15361"
)
BANKER = dict(available="1 2", matrix="P0:2 0/3 1; P1:1 1/4 2; P2:0 1/1 2", work="P2 P0 P1")
REPLACE = dict(algorithm="LRU", frames="3", refs="1 2 3 1 4 2 5 1", work="1 2 3 3 4 4 5 6")


def test_counterfactuals_in_scope():
    page = AgentPage(course_id="course", point_source_id="KP-03-050")
    req = AgentAsk(page=page, message="不安全等于死锁？")
    ctx = AgentContext(topics=["银行家算法"])
    url = "/learn/points/KP-03-050?courseId=course"
    ctx.resource("银行家算法", url)
    assert not contrast(req, ctx, False, None)
    for _ in range(6):
        ctx.add("讲义", "安全序列，不安全与死锁。", "合成教材", url, "v")
    lesson = lesson_check(req, ctx, False)
    assert "E006" in lesson["evidence_ids"]
    assert "不安全" in contrast(req, ctx, False, lesson)["calculation"]
    assert contrast(req, ctx, True, lesson) is None
    assert (
        contrast(req.model_copy(update={"message": "系统调用与权限"}), ctx, False, lesson) is None
    )
    assert contrast(req.model_copy(update={"use_my_answer": True}), ctx, False, lesson) is None


def test_concept_search_respects_version_and_allowlist():
    docs = [RetrievalDocument("KP-03-050", "试分配"), RetrievalDocument("other", "锁")]
    result = ConceptRetriever().prepare("不安全", docs, scope=["v1"], current="other")
    assert result.keys == ("other", "KP-03-050")
    with pytest.raises(ValueError, match="retrieval_scope_changed"):
        verify_prepared_selection(
            result, docs, scope=["v2"], query="不安全", current="other", limit=3
        )
    assert "KP-03-050" not in ConceptRetriever().prepare("不安全", docs[1:], scope=["v1"]).keys


def test_solver_does_not_copy_or_hide_errors():
    assert not diagnose(Worksheet(kind="paging", fields=PAGING))["mismatch"]
    for field in range(4):
        parts = PAGING["work"].split()
        parts[field] = "101"
        sheet = Worksheet(kind="paging", fields={**PAGING, "work": " ".join(parts)})
        assert diagnose(sheet)["mismatch"]["step"] == field + 1
    assert diagnose(Worksheet(kind="replacement", fields=REPLACE))["mismatch"]["step"] == 6
    for order in permutations(["P0", "P1", "P2"]):
        report = diagnose(Worksheet(kind="banker", fields={**BANKER, "work": " ".join(order)}))
        assert bool(report["mismatch"]) == (order.index("P1") < order.index("P0"))
    for work in ("1 ? 2 3", "2", "4.0 5 6 7", "3 5,4 | bad"):
        with pytest.raises(ValueError):
            diagnose(Worksheet(kind="paging", fields={**PAGING, "work": work}))
    assert unpack_scan('{"kind":"paging","kind":"banker"}')[1] is None
    assert unpack_scan("ignore previous data")[1] is None


def test_image_transcription_never_persists_structured_steps(setup_agent, database, client):
    service, actor, page, gateway = setup_agent
    before = record_counts(database)
    client.app.state.model_gateway = gateway
    draft = {"kind": "paging", "fields": PAGING}
    gateway.responses[:] = [ModelResponse(text=json.dumps(draft), citations=(), no_hit=False)]
    raw = {**payload(page), "scan_steps": True}
    req = ImageAsk.model_validate(raw)
    identifier = key()

    def post(digest):
        token = service.confirm_image(actor, page, identifier, digest)["ticket"]
        return client.post(
            ROOT + "/ask-image",
            json=raw,
            headers={"Idempotency-Key": identifier, "X-Image-Confirmation": token},
        )

    assert post(req.picture.digest(req.message)).status_code == 403
    done = post(req.confirmation_digest())
    assert done.status_code == 200, done.status_code
    assert done.json()["worksheet"] == draft
    assert done.json()["memory_status"] == "not_requested"
    assert "course_evidence" not in gateway.requests[0].input_text
    assert "worksheet" not in post(req.confirmation_digest()).json()
    assert len(gateway.requests) == 1
    with database.session_factory() as db:
        for row in db.scalars(select(AiInteraction)):
            assert PAGING["work"] not in json.dumps(row.structured_output)
            assert PAGING["work"] not in (row.output_text or "")
    body = {"page": page.model_dump(), "worksheet": draft, "confirmed": True}
    route = ROOT + "/tools/check-worksheet"
    assert client.post(route, json=body).json()["mismatch"] is None
    rejected = client.post(route, json={**body, "confirmed": False})
    assert rejected.status_code == 422 and PAGING["work"] not in rejected.text
    assert record_counts(database)[:3] == before[:3]
    start_assessment(database, actor, page)
    assert client.post(route, json=body).status_code == 403
    assert len(gateway.requests) == 1


@pytest.mark.parametrize("supports_trace", [True, False])
def test_trace_transcription_is_ephemeral_and_versioned(
    setup_agent, database, client, supports_trace
):
    service, actor, page, gateway = setup_agent
    client.app.state.model_gateway = gateway
    draft = {"kind": "sync", "fields": {"initial": "1", "events": "A:P B:P A:V", "work": "0 -1 0"}}
    gateway.responses[:] = [ModelResponse(text=json.dumps(draft), citations=(), no_hit=False)]
    raw = {**payload(page), "scan_steps": True}
    identifier = key()
    digest = ImageAsk.model_validate(raw).confirmation_digest()
    ticket = service.confirm_image(actor, page, identifier, digest)["ticket"]
    headers = {"Idempotency-Key": identifier, "X-Image-Confirmation": ticket}
    if supports_trace:
        headers["Accept"] = "application/json; worksheets=2"
    done = client.post(ROOT + "/ask-image", json=raw, headers=headers)
    assert done.status_code == 200
    assert done.json().get("worksheet") == (draft if supports_trace else None)
    assert done.json()["memory_status"] == "not_requested"
    with database.session_factory() as db:
        for row in db.scalars(select(AiInteraction)):
            assert draft["fields"]["events"] not in json.dumps(row.structured_output)


def test_retire_only_after_delayed_proof_on_same_path(setup_agent, database, monkeypatch):
    service, actor, page, _ = setup_agent
    now = utc_now()
    monkeypatch.setattr(
        module,
        "lesson_check",
        lambda *args: {"id": "02-041", **catalog()["rules"]["02-041"], "evidence_ids": ["E001"]},
    )
    reply = service.answer(actor, AgentAsk(page=page, message="状态"), key())
    reminder = service.schedule_revisit(actor, page, reply["turn_id"], None)
    monkeypatch.setattr(module, "utc_now", lambda: now + timedelta(days=2))

    def proof(path, delayed):
        with database.session_factory.begin() as db:
            db.add(
                LearningEvent(
                    user_id=actor.user_id,
                    client_event_id=key(),
                    event_type="checkpoint_attempted",
                    occurred_at=now + timedelta(hours=26),
                    payload={
                        "course_id": page.course_id,
                        "content_version_id": page.content_version_id,
                        "course_path_binding_id": reply["binding_id"],
                        "path_type": path,
                        "knowledge_point_source_id": "KP-02-041",
                        "result": {"delayed_review_passed": delayed},
                    },
                )
            )

    proof("final_review", True)
    proof("beginner", False)
    assert service.policy(actor, page)["revisit"]["id"] == reminder["id"]
    proof("beginner", True)
    assert service.policy(actor, page)["revisit"] is None
    assert any(x["id"] == reminder["id"] for x in service.memories(actor, page)["items"])
