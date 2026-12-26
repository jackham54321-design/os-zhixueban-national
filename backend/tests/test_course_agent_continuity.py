import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from test_course_agent_service import ask, key, response
from test_course_agent_service import setup_agent as setup_agent

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.qa.course_agent_authority import (
    CourseAgentError,
    require_agent_authority,
)
from os_agent_system.modules.qa.course_agent_service import (
    CONVERSATION,
    MEMORY,
    TURN,
    CourseAgentService,
)


def test_old_memories_conversations_and_turns_remain_reachable_with_pagination(setup_agent):
    service, actor, page, _gateway = setup_agent
    initial = service.answer(actor, ask(page), key())
    with service.sessions.begin() as session:
        authority = require_agent_authority(session, actor, service.settings, page)
        for i in range(51):
            for purpose, data in (
                (MEMORY, {"kind": "open_question", "text": f"合成疑问{i}"}),
                (CONVERSATION, {"title": f"合成对话{i}"}),
            ):
                session.add(
                    service._new_row(actor, authority, purpose, key(), data, page.path_type)
                )
        for i in range(105):
            session.add(
                service._new_row(
                    actor,
                    authority,
                    TURN,
                    key(),
                    {"conversation_id": initial["conversation_id"], "question": f"合成提问{i}"},
                    page.path_type,
                )
            )
    for method, count in ((service.memories, 51), (service.conversations, 52)):
        first = method(actor, page)
        second = method(actor, page, first["next_offset"])
        assert len(first["items"]) == 50 and len(second["items"]) == count - 50
        assert not {r["id"] for r in first["items"]} & {r["id"] for r in second["items"]}
        assert second["next_offset"] is None
    first = service.conversation(actor, page, initial["conversation_id"])
    second = service.conversation(actor, page, initial["conversation_id"], first["next_offset"])
    assert len(first["turns"]) == 100 and len(second["turns"]) == 6


def test_memory_failure_preserves_answer_and_separate_retry_is_idempotent(setup_agent):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), ModelGatewayError("memory_timeout")]
    identifier = key()
    request = ask(page, "我喜欢具体例子")
    answer = service.answer(actor, request, identifier)
    assert answer["memory_status"] == "pending"
    assert service.answer(actor, request, identifier) == answer
    assert len(gateway.requests) == 2
    gateway.responses = [response(memory="偏好具体例子")]
    assert service.summarize_memory(actor, page, answer["turn_id"])["status"] == "updated"
    assert service.summarize_memory(actor, page, answer["turn_id"])["status"] == "updated"
    assert len(service.memories(actor, page)["items"]) == 1 and len(gateway.requests) == 3


def test_restored_snapshot_excludes_later_answers_using_forgotten_memory(
    setup_agent, database, tmp_path
):
    service, actor, page, gateway = setup_agent
    echoed = json.loads(response().text)
    echoed["paragraphs"][1]["text"] = "MEMORY_ECHO_SENTINEL 被引用到了后续回答"
    gateway.responses = [
        response(),
        response(memory="偏好 MEMORY_ECHO_SENTINEL"),
        replace(response(), text=json.dumps(echoed)),
        response(),
    ]
    first = service.answer(actor, ask(page, "我喜欢先看具体例子"), key())
    later_request = ask(page, "再解释一下", conversation_id=first["conversation_id"])
    later_key = key()
    service.answer(actor, later_request, later_key)
    memory = service.memories(actor, page)["items"][0]
    backup = tmp_path / "before-forget-with-derived-answer.db"
    shutil.copy2(Path(database.engine.url.database), backup)
    service.change_memory(actor, page, memory["id"], None)
    restored_db = Database("sqlite+pysqlite:///" + str(backup))
    restored = CourseAgentService(restored_db.session_factory, gateway, service.settings)
    try:
        restored.answer(
            actor, ask(page, "继续当前概念", conversation_id=first["conversation_id"]), key()
        )
        prompt = next(
            r.input_text for r in reversed(gateway.requests) if r.purpose != "global_course_memory"
        )
        assert "MEMORY_ECHO_SENTINEL" not in prompt
        with pytest.raises(CourseAgentError, match="memory_changed"):
            restored.answer(actor, later_request, later_key)
    finally:
        restored_db.engine.dispose()


def test_forget_during_auto_summary_does_not_publish_rejected_answer_through_recovery(setup_agent):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="偏好具体例子")]
    service.answer(actor, ask(page), key())
    memory = service.memories(actor, page)["items"][0]
    gateway.responses = [response(), response(memory="新的合成偏好")]

    def forget():
        if gateway.requests[-1].purpose == "global_course_memory":
            service.change_memory(actor, page, memory["id"], None)

    gateway.on_generate = forget
    identifier = key()
    with pytest.raises(CourseAgentError, match="memory_changed"):
        service.answer(actor, ask(page, "后续问题"), identifier)
    status = service.request_status(actor, page, identifier)
    assert status["status"] == "failed"
    assert status["turn"]["response"] is None
    assert all(
        t["response"] is None
        for t in service.conversation(actor, page, status["conversation_id"])["turns"]
    )


def test_corrected_memory_is_still_derived_from_its_original_conversation(setup_agent):
    service, actor, page, gateway = setup_agent
    gateway.responses = [response(), response(memory="偏好具体例子")]
    first = service.answer(actor, ask(page), key())
    memory = service.memories(actor, page)["items"][0]
    service.change_memory(actor, page, memory["id"], "纠正为先说明定义")
    assert service.memories(actor, page)["items"][0]["manual"]
    service.forget_conversation(actor, page, first["conversation_id"])
    assert service.memories(actor, page)["items"] == []
