"""Scoped synthetic races for privacy recovery; never contacts a model provider."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from test_course_agent_postgres import native as native
from test_course_agent_service import ask, key, response
from test_exam_training_postgres_integration import pg as pg
from test_school_final_production_postgres import school as school

from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa.course_agent_notice import NOTICE_SHA256


def _memory(native):
    service, actor, page, gateway, actors = native
    gateway.responses = [response(), response(memory="合成旧偏好")]
    service.answer(actor, ask(page, "合成偏好"), key())
    target = service.memories(actor, page)["items"][0]["id"]
    return service, actor, page, actors, target


def test_repeated_forget_serializes_and_appends_only_one_tombstone(native):
    service, actor, page, actors, target = _memory(native)
    barrier = Barrier(2)

    def forget():
        barrier.wait(timeout=10)
        return service.change_memory(actor, page, target, None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(forget), pool.submit(forget)
        assert first.result(timeout=15)["forgotten"] == target
        assert second.result(timeout=15)["forgotten"] == target
    journal = service._journal()
    assert target in journal.read(actor.user_id).record_ids
    fd = journal._open()
    try:
        rows = journal._read(fd)
    finally:
        import os
        os.close(fd)
    assert sum(target in row.get("records", []) for row in rows) == 1
    other = actors["other"]
    service.consent(other, page, NOTICE_SHA256, True)
    with pytest.raises(CourseAgentError) as caught:
        service.privacy_forget_status(other, page, target, "memory")
    assert caught.value.status == 404


@pytest.mark.parametrize("first", ["edit", "forget"])
def test_edit_and_recovery_forget_have_honest_serial_outcomes(native, first):
    service, actor, page, _actors, target = _memory(native)
    if first == "edit":
        service.change_memory(actor, page, target, "合成新偏好")
        head = service._journal().read(actor.user_id).head
        service.change_memory(actor, page, target, None)
        assert service._journal().read(actor.user_id).head == head
        assert any(item["text"] == "合成新偏好" for item in service.memories(actor, page)["items"])
    else:
        service.change_memory(actor, page, target, None)
        head = service._journal().read(actor.user_id).head
        with pytest.raises(CourseAgentError, match="global_qa_memory_changed"):
            service.change_memory(actor, page, target, "合成新偏好")
        assert service._journal().read(actor.user_id).head == head
        assert not service.memories(actor, page)["items"]
    assert service.privacy_forget_status(actor, page, target, "memory") == {"confirmed": True}
