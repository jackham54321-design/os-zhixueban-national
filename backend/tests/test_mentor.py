import base64
import json
import zlib
from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from test_course_agent_service import key
from test_study_tools_api import ROOT, record_counts, start_assessment
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.learning.checkpoints import CheckpointFact
from os_agent_system.modules.qa import course_agent_service as module
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa.course_agent_context import AgentContext
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, ImageAsk
from os_agent_system.modules.qa.course_agent_prompt import build_agent_prompt
from os_agent_system.modules.qa.lesson_checks import catalog, choose_teaching_move, lesson_check
from os_agent_system.modules.qa.vision import Picture


def payload(page, tone=50):
    return {
        "page": page.model_dump(),
        "message": "请读图",
        "image_consent": "bailian-image-once-v1",
        "picture": {
            "width": 32,
            "height": 32,
            "raster": base64.b64encode(zlib.compress(bytes([tone]) * 1024)).decode(),
        },
    }


def test_image_api(setup_agent, client, database):
    service, actor, page, gateway = setup_agent
    client.app.state.model_gateway = gateway
    before = record_counts(database)
    body = payload(page)
    headers = {"Idempotency-Key": key()}

    def post(b):
        return client.post(ROOT + "/ask-image", json=b, headers=headers)

    assert service.policy(actor, page)["vision_available"]
    invalid = post({**body, "image_consent": "no"})
    assert invalid.status_code == 422 and body["picture"]["raster"] not in invalid.text
    assert post({**body, "message": "x" * 70000}).status_code == 413
    for extra in (
        {"use_my_answer": True},
        {"conversation_id": "elsewhere"},
        {"prepare_problem": True},
        {"picture": {"url": "https://example.invalid/"}},
    ):
        assert post({**body, **extra}).status_code == 422
    assert post(body).status_code == 403
    image = ImageAsk.model_validate(body)
    confirm = {
        "page": body["page"],
        "digest": image.picture.digest(image.message),
        "confirm_once": True,
    }
    ticket = client.post(ROOT + "/confirm-image", json=confirm, headers=headers).json()["ticket"]
    headers["X-Image-Confirmation"] = ticket
    assert post({**body, "message": "另外的问题"}).status_code == 403
    assert post(payload(page, 100)).status_code == 403
    assert not gateway.requests
    answer = post(body)
    assert answer.status_code == 200, answer.text[:140]
    reply = answer.json()
    assert reply["memory_status"] == "not_requested" and "lesson_check" not in reply
    assert post(body).json() == reply
    assert post(payload(page, 100)).status_code == 403
    assert len(gateway.requests) == 1
    sent = gateway.requests[0]
    assert sent.purpose == "global_course_qa" and sent.image.startswith("data:image/png;base64,")
    assert sent.image not in repr(sent) and "data:image" not in sent.input_text
    assert body["picture"]["raster"] not in sent.input_text
    with database.session_factory() as session:
        for row in session.scalars(select(AiInteraction)):
            saved = json.dumps(row.structured_output)
            assert "data:image" not in saved and body["picture"]["raster"] not in saved
    with pytest.raises(CourseAgentError, match="memory_source_not_allowed"):
        service.summarize_memory(actor, page, reply["turn_id"])
    assert record_counts(database)[:3] == before[:3]
    start_assessment(database, actor, page)
    assert not service.policy(actor, page)["vision_available"]
    assert post(body).status_code == 403
    service.forget_conversation(actor, page, reply["conversation_id"])
    with database.session_factory() as session:
        assert session.get(AiInteraction, reply["turn_id"]).request_fingerprint is None
    assert len(gateway.requests) == 1


def test_pixels_reject_malformed_and_oversize():
    for raw in (b"x" * 10, b"x" * 257, b"x" * 500000):
        with pytest.raises(ValidationError):
            Picture(width=16, height=16, raster=base64.b64encode(zlib.compress(raw)).decode())
    for raw in (zlib.compress(b"x" * 256) + b"metadata", zlib.compress(b"x" * 256)[:-1]):
        with pytest.raises(ValidationError):
            Picture(width=16, height=16, raster=base64.b64encode(raw).decode())


def test_teaching_uses_only_bound_practice_evidence():
    def move(correct, transfer=False, independent=False, delayed=False):
        fact = CheckpointFact(
            "course",
            "version",
            "binding",
            "point",
            "beginner",
            "block",
            "event",
            correct,
            transfer,
            independent,
            delayed,
            utc_now(),
        )
        assert choose_teaching_move([fact], "other", "beginner") is None
        assert choose_teaching_move([fact], "point", "exam_408") is None
        return choose_teaching_move([fact], "point", "beginner")

    assert choose_teaching_move([], "point", "beginner") is None
    assert (
        len(
            {
                move(False),
                move(True),
                move(True, True),
                move(True, True, True),
                move(True, delayed=True),
            }
        )
        == 5
    )
    assert move(False, True, True) == move(False)


def test_projection(setup_agent):
    _, _, page, _ = setup_agent
    assert len(catalog()["anchors"]) == 145
    assert set(catalog()["anchors"].values()) == set(catalog()["rules"])
    assert all(
        type(row["correct"]) is bool and row["transfer"].endswith("？")  # noqa: RUF001
        for row in catalog()["rules"].values()
    )
    page = page.model_copy(update={"point_source_id": "KP-02-041"})
    req = AgentAsk(page=page, message="现在呢")
    ctx = AgentContext(topics=["进程状态"])
    url = "/learn/points/KP-02-041?courseId=x"
    ctx.resource("进程状态", url)
    assert lesson_check(req, ctx, False) is None
    ctx.add("条件", "等待处理机", "讲义", url + "#a", "one")
    assert lesson_check(req, ctx, True) is None
    assert lesson_check(ImageAsk.model_validate(payload(page)), ctx, False) is None
    assert lesson_check(req, ctx, False)["id"] == "02-041"
    prompt = build_agent_prompt(
        req, ctx, summary={}, shared_answers=[], history=[], memories=[], assessment_limited=False
    )
    assert "lesson_lens" in prompt and "运行所缺条件" in prompt and "时间片用完" not in prompt


@pytest.mark.parametrize(("prediction", "days"), [(True, 3), (False, 1), (None, 1)])
def test_revisit(setup_agent, client, database, monkeypatch, prediction, days):
    service, actor, page, gateway = setup_agent
    client.app.state.model_gateway = gateway
    before = record_counts(database)
    check = {"id": "02-041", **catalog()["rules"]["02-041"], "evidence_ids": ["E001"]}
    monkeypatch.setattr(module, "lesson_check", lambda *args: check)
    answer = service.answer(actor, AgentAsk(page=page, message="这节课怎么学"), key())
    assert answer["lesson_check"] == {k: check[k] for k in ("id", "concept", "claim")}
    body = {
        "page": page.model_dump(),
        "prediction": prediction,
        "turn_id": answer["turn_id"],
        "remember": True,
    }

    def post(**kw):
        return client.post(ROOT + "/memories/revisit", json={**body, **kw})

    decision = client.post(
        ROOT + "/tools/check-lesson", json={k: v for k, v in body.items() if k != "remember"}
    ).json()
    assert decision["matched"] is (prediction is True)
    assert decision["reason"] == check["reason"] and "transfer" not in decision
    assert post(remember=False).status_code == 422
    assert post(turn_id="not-mine").status_code == 404
    start = utc_now()
    response = post()
    assert response.status_code == 200, response.text[:160]
    scheduled = response.json()
    assert post().json() == scheduled
    assert scheduled["due"] == pytest.approx(start.timestamp() + days * 86400, abs=4, rel=0)
    assert service.policy(actor, page)["revisit"] is None
    monkeypatch.setattr(module, "utc_now", lambda: start + timedelta(days=days, minutes=1))
    assert service.policy(actor, page)["revisit"] == {
        "id": scheduled["id"],
        "question": check["transfer"],
    }
    assert (
        service.policy(actor, page.model_copy(update={"formal_assessment": True}))["revisit"]
        is None
    )
    assert service.memories(actor, page)["items"][0]["due"] == scheduled["due"]
    service.change_memory(actor, page, scheduled["id"], None)
    assert service.policy(actor, page)["revisit"] is None
    assert record_counts(database)[:3] == before[:3]
    start_assessment(database, actor, page)
    during = record_counts(database)
    assert post().status_code == 403
    assert record_counts(database) == during
