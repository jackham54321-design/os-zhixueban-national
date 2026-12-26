# Chinese punctuation is intentional in isolated test inputs.
# ruff: noqa: RUF001
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

import pytest
from sqlalchemy import select
from test_course_agent_followup_retrieval import RecordingRetriever
from test_course_agent_postgres import native as native
from test_course_agent_service import ask, key, response
from test_exam_training_postgres_integration import pg as pg
from test_school_final_production_postgres import school as school

from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa.course_agent_notice import NOTICE_SHA256
from os_agent_system.modules.qa.course_agent_service import FOLLOWUP_CLARIFICATION


def clarified_flow(native):
    service, actor, page, gateway, actors = native
    page = page.model_copy(update={"school_topic": "problem:address"})
    service.settings.global_qa_contextual_followup_enabled = False
    retriever = service.retriever = RecordingRetriever()
    previous = json.loads(response().text)
    previous["paragraphs"] = [{"kind": "supplement", "text": "互斥和不可剥夺。",
                                "evidence_ids": []}]
    ambiguous = json.loads(response().text)
    ambiguous["paragraphs"] = [{"kind": "clarification", "text": "是分页吗？",
                                 "evidence_ids": []}]
    gateway.responses = [
        replace(response(), text=json.dumps(previous, ensure_ascii=False)),
        replace(response(), text=json.dumps(ambiguous, ensure_ascii=False)),
        response(),
    ]
    first = service.answer(actor, ask(page, "死锁的四个必要条件是什么？"), key())
    second = service.answer(
        actor, ask(page, "这一步为什么要这样判断？", conversation_id=first["conversation_id"]),
        key(),
    )
    assert second["paragraphs"][0]["text"] == FOLLOWUP_CLARIFICATION
    return service, actor, page, gateway, actors, retriever, first


def test_keyword_recovery_replays_on_real_postgres_without_cross_student_access(native):
    service, actor, page, gateway, actors, retriever, first = clarified_flow(native)
    request = ask(page, "不可剥夺", conversation_id=first["conversation_id"])
    identifier = key()
    result = service.answer(actor, request, identifier)
    assert retriever.queries[-1] == "不可剥夺\n死锁的四个必要条件是什么？"
    assert service.answer(actor, request, identifier) == result
    other = actors["other"]
    service.consent(other, page, NOTICE_SHA256, True)
    calls = len(gateway.requests)
    with pytest.raises(CourseAgentError, match="global_qa_item_not_found"):
        service.answer(
            other, ask(page, "不可剥夺", conversation_id=first["conversation_id"]), key()
        )
    assert len(gateway.requests) == calls


def test_keyword_retrieval_forgetting_before_dispatch_on_real_postgres(native):
    service, actor, page, gateway, _actors, retriever, first = clarified_flow(native)
    calls = len(gateway.requests)
    retriever.on_prepare = lambda: service.forget_conversation(
        actor, page, first["conversation_id"]
    )
    with pytest.raises(CourseAgentError):
        service.answer(
            actor, ask(page, "不可剥夺", conversation_id=first["conversation_id"]), key()
        )
    assert len(gateway.requests) == calls


def test_unanchored_followup_uses_own_history_and_replays_in_real_postgres(native):
    service, actor, page, gateway, _ = native
    service.settings.global_qa_contextual_followup_enabled = True
    page = page.model_copy(update={"school_topic": None})
    retriever = service.retriever = RecordingRetriever()
    gateway.responses = [response(), response()]
    first = service.answer(actor, ask(page, "分页的页内偏移有什么作用？"), key())
    followup = ask(page, "这一步为什么要这样判断？", conversation_id=first["conversation_id"])
    identifier = key()
    result = service.answer(actor, followup, identifier)
    assert "分页的页内偏移有什么作用？" in retriever.queries[-1]
    assert service.answer(actor, followup, identifier) == result
    assert len(retriever.queries) == 2


def test_other_student_cannot_use_a_conversation_as_retrieval_context(native):
    service, actor, page, gateway, actors = native
    service.settings.global_qa_contextual_followup_enabled = True
    page = page.model_copy(update={"school_topic": None})
    service.retriever = RecordingRetriever()
    first = service.answer(actor, ask(page, "分页的页内偏移有什么作用？"), key())
    other = actors["other"]
    service.consent(other, page, NOTICE_SHA256, True)
    calls = len(gateway.requests)
    with pytest.raises(CourseAgentError, match="global_qa_item_not_found"):
        service.answer(
            other,
            ask(page, "这一步为什么要这样判断？", conversation_id=first["conversation_id"]),
            key(),
        )
    assert len(gateway.requests) == calls


def test_anchored_followup_keeps_own_page_and_replays_in_real_postgres(native):
    service, actor, page, gateway, _ = native
    service.settings.global_qa_contextual_followup_enabled = True
    retriever = service.retriever = RecordingRetriever()
    gateway.responses = [response(), response()]
    previous = "信号量的 P 操作和 V 操作分别做什么？"
    first = service.answer(actor, ask(page, previous), key())
    followup = ask(page, "这一步为什么要这样判断？", conversation_id=first["conversation_id"])
    identifier = key()
    result = service.answer(actor, followup, identifier)
    assert previous in retriever.queries[-1]
    assert retriever.current[-1] == page.school_topic
    assert service.answer(actor, followup, identifier) == result


def test_anchored_followup_after_page_change_does_not_borrow_old_question(native):
    service, actor, page, gateway, _ = native
    service.settings.global_qa_contextual_followup_enabled = True
    retriever = service.retriever = RecordingRetriever()
    gateway.responses = [response(), response()]
    first = service.answer(actor, ask(page, "进程和线程有何区别？"), key())
    other = page.model_copy(update={"school_topic": "essential:deadlock-basics"})
    followup = "这一步为什么要这样判断？"
    service.answer(actor, ask(other, followup, conversation_id=first["conversation_id"]), key())
    assert retriever.queries[-1] == followup
    assert retriever.current[-1] == other.school_topic


def test_anchored_followup_does_not_assume_missing_stage_matches(native):
    service, actor, page, gateway, _ = native
    service.settings.global_qa_contextual_followup_enabled = True
    retriever = service.retriever = RecordingRetriever()
    gateway.responses = [response(), response()]
    first = service.answer(actor, ask(page, "进程和线程有何区别？"), key())
    next_page = page.model_copy(update={"stage_source_id": "STG-01-1"})
    followup = "这一步为什么要这样判断？"
    service.answer(actor, ask(next_page, followup, conversation_id=first["conversation_id"]), key())
    assert retriever.queries[-1] == followup


def test_anchored_followup_does_not_assume_missing_page_matches(native):
    service, actor, page, gateway, _ = native
    service.settings.global_qa_contextual_followup_enabled = True
    retriever = service.retriever = RecordingRetriever()
    gateway.responses = [response(), response()]
    first = service.answer(actor, ask(page, "进程和线程有何区别？"), key())
    next_page = page.model_copy(update={"school_topic": None})
    followup = "这一步为什么要这样判断？"
    service.answer(actor, ask(next_page, followup, conversation_id=first["conversation_id"]), key())
    assert retriever.queries[-1] == followup


def test_forget_during_followup_generation_never_publishes_the_result(native):
    service, actor, page, gateway, _ = native
    page = page.model_copy(update={"school_topic": "problem:address"})
    service.retriever = RecordingRetriever()
    previous = json.loads(response().text)
    previous["paragraphs"] = [{"kind": "supplement", "text": "互斥和不可剥夺。",
                                "evidence_ids": []}]
    ambiguous = json.loads(response().text)
    ambiguous["paragraphs"] = [{"kind": "clarification", "text": "你指的是哪个？",
                                 "evidence_ids": []}]
    gateway.responses = [
        replace(response(), text=json.dumps(previous, ensure_ascii=False)),
        replace(response(), text=json.dumps(ambiguous, ensure_ascii=False)),
    ]
    first = service.answer(actor, ask(page, "死锁的条件有哪些？"), key())
    entered, release = Event(), Event()

    def wait_during_model_call():
        entered.set()
        assert release.wait(10)

    gateway.on_generate = wait_during_model_call
    identifier = key()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            service.answer, actor,
            ask(page, "这一步为什么要这样判断？", conversation_id=first["conversation_id"]),
            identifier,
        )
        try:
            assert entered.wait(10)
            service.forget_conversation(actor, page, first["conversation_id"])
        finally:
            release.set()
        with pytest.raises(CourseAgentError):
            future.result(timeout=10)
    with service.sessions() as session:
        row = session.scalar(
            select(AiInteraction).where(AiInteraction.client_request_id == identifier)
        )
        assert row is not None and row.processing_status != "completed"
        assert row.output_text is None and "response" not in row.structured_output
