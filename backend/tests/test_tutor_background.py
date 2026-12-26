"""Isolated SQLite and held provider responses, no network calls."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import select
from test_course_agent_service import ask, key, response
from test_course_agent_service import setup_agent as setup_agent
from test_study_tools_api import start_assessment

from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.qa.course_agent_api import MemoryWorkers
from os_agent_system.modules.qa.course_agent_notice import NOTICE_SHA256
from os_agent_system.modules.qa.course_agent_service import MEMORY, MEMORY_JOB


def test_answer_visible_while_memory_blocked(client, setup_agent, database):
    _service, actor, page, gateway = setup_agent
    client.app.state.settings.global_qa_background_memory = True
    client.app.state.model_gateway = gateway
    gateway.responses = [response(), response(memory="偏好画时间线")]
    began, release = Event(), Event()

    def block_only_memory():
        if gateway.requests[-1].purpose == "global_course_memory":
            began.set()
            assert release.wait(10)

    gateway.on_generate = block_only_memory
    request_id = key()

    def post():
        return client.post(
            "/api/v1/learning/global-qa/ask",
            json=ask(page, "讲调度时我喜欢先画时间线").model_dump(),
            headers={"Idempotency-Key": request_id},
        )

    with ThreadPoolExecutor(max_workers=1) as worker:
        first = worker.submit(post)
        try:
            assert began.wait(5)
            result = first.result(timeout=2)
            assert result.status_code == 200
            assert result.json()["memory_status"] == "pending"
            assert post().json() == result.json()
            assert len(gateway.requests) == 2
        finally:
            release.set()
    # Wait on a sentinel queued on the same FIFO lane.
    done = Event()
    assert client.app.state.global_qa_memory_workers.submit(actor.user_id, done.set)
    assert done.wait(5)
    replay = post().json()
    assert replay["memory_status"] == "updated"
    assert replay["paragraphs"] == result.json()["paragraphs"]
    assert len(gateway.requests) == 2
    with database.session_factory() as db:
        assert db.scalar(select(AiInteraction).where(AiInteraction.purpose == MEMORY))


@pytest.mark.parametrize(
    "action", ["withdraw", "reenable", "forget", "assessment", "budget", "expire"]
)
def test_queued_task_rechecks_before_sending(setup_agent, database, action):
    service, actor, page, gateway = setup_agent
    waiting = []
    service.submit_memory = lambda owner, task: waiting.append(task) is None
    reply = service.answer(actor, ask(page), key())
    assert len(waiting) == 1 and len(gateway.requests) == 1
    if action in ("withdraw", "reenable"):
        service.consent(actor, page, NOTICE_SHA256, False)
        if action == "reenable":
            service.consent(actor, page, NOTICE_SHA256, True)
    elif action == "forget":
        service.forget_conversation(actor, page, reply["conversation_id"])
    elif action == "assessment":
        start_assessment(database, actor, page)
    elif action == "expire":
        with database.session_factory.begin() as session:
            turn = session.get(AiInteraction, reply["turn_id"])
            turn.structured_output = {**turn.structured_output, "memory_deadline": 1}
    else:
        service.settings.global_qa_daily_request_limit = 1
    waiting[0]()
    assert len(gateway.requests) == 1
    with database.session_factory() as db:
        assert (
            db.scalar(select(AiInteraction).where(AiInteraction.purpose.in_((MEMORY, MEMORY_JOB))))
            is None
        )
        if action == "forget":
            assert db.get(AiInteraction, reply["turn_id"]).structured_output == {"forgotten": True}


def test_worker_failure_and_duplicate_never_repeat_or_lose_answer(setup_agent):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), ModelGatewayError("provider_timeout")]
    waiting = []
    service.submit_memory = lambda owner, task: waiting.append(task) is None
    request_id = key()
    first = service.answer(actor, ask(page), request_id)
    waiting[0]()
    waiting[0]()
    again = service.answer(actor, ask(page), request_id)
    assert again["paragraphs"] == first["paragraphs"] and again["memory_status"] == "skipped"
    assert len(gateway.requests) == 2 and len(waiting) == 1


def test_withdraw_after_dispatch_drops_background_result(setup_agent, database):
    service, actor, page, gateway = setup_agent
    waiting = []
    service.submit_memory = lambda owner, task: waiting.append(task) is None
    gateway.responses = [response(), response(memory="不应保存的偏好")]
    service.answer(actor, ask(page), key())
    gateway.on_generate = lambda: service.consent(actor, page, NOTICE_SHA256, False)
    waiting[0]()
    with database.session_factory() as db:
        assert db.scalar(select(AiInteraction).where(AiInteraction.purpose == MEMORY)) is None
        assert (
            db.scalar(
                select(AiInteraction).where(AiInteraction.purpose == MEMORY_JOB)
            ).processing_status
            == "failed"
        )


def test_full_queue_preserves_answer_and_order(setup_agent):
    service, actor, page, gateway = setup_agent
    workers = MemoryWorkers()
    started, unblock, done = Event(), Event(), Event()
    calls = []
    try:
        assert workers.submit(actor.user_id, lambda: (started.set(), unblock.wait(10)))
        assert started.wait(2)
        for i in range(2):
            assert workers.submit(actor.user_id, lambda i=i: calls.append(i))
        assert workers.submit(actor.user_id, done.set)
        service.submit_memory = workers.submit
        reply = service.answer(actor, ask(page), key())
        assert reply["paragraphs"] and reply["memory_status"] == "skipped"
        assert len(gateway.requests) == 1
        unblock.set()
        assert done.wait(2) and calls == [0, 1]
    finally:
        unblock.set()
        workers.shutdown()
    assert not workers.submit(actor.user_id, done.set)
