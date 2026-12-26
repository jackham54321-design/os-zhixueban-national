"""Optional local BGE check over authored school materials, with a fake answer gateway."""
# ruff: noqa: RUF001
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import pytest
from test_course_agent_service import ask, key, response
from test_course_agent_service import setup_agent as setup_agent

from os_agent_system.modules.learning.school_final_bank import BANK_SHA256
from os_agent_system.modules.qa.course_agent_context import _question_text, static_lessons
from os_agent_system.modules.qa.course_agent_contract import AgentPage
from os_agent_system.modules.qa.course_agent_hybrid import ScopedHybridRetriever
from os_agent_system.modules.qa.course_agent_notice import NOTICE_SHA256
from os_agent_system.modules.qa.course_agent_service import FOLLOWUP_CLARIFICATION
from os_agent_system.modules.qa.local_semantic_model import LocalSemanticModel

MODEL_DIR = os.environ.get("OS_AGENT_TEST_BGE_DIR")


@pytest.mark.skipif(not MODEL_DIR, reason="local BGE fixture is optional")
def test_actual_school_retriever_uses_eligible_followup_and_keeps_topic_switch(setup_agent):
    import torch

    service, actor, original_page, gateway = setup_agent
    service.settings.global_qa_contextual_followup_enabled = True
    service.settings.school_final_bank_enabled = True
    service.settings.school_final_bank_sha256 = BANK_SHA256
    service.settings.school_final_course_id = original_page.course_id
    page = AgentPage(course_id=original_page.course_id, path_type="final_review")
    service.consent(actor, page, NOTICE_SHA256, True)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    assert MODEL_DIR is not None
    encoder = LocalSemanticModel(Path(MODEL_DIR), "bge-small-zh-v1.5", device=device)

    class RecordingEncoder:
        def __init__(self):
            self.queries: list[str] = []

        def encode(self, texts, *, query=False, batch_size=8):
            if query:
                self.queries.extend(texts)
            return encoder.encode(texts, query=query, batch_size=batch_size)

    recording = RecordingEncoder()
    service.retriever = ScopedHybridRetriever(recording, minimum_similarity=0.50)
    # The retrieval test must not assume E001 remains citable: an unanchored
    # lesson may start with a filtered heading rather than substantive evidence.
    raw = json.loads(response().text)
    raw["paragraphs"] = [{"kind": "supplement", "text": "合成检索对照。", "evidence_ids": []}]
    raw["resource_ids"] = []
    fake = replace(response(), text=json.dumps(raw, ensure_ascii=False))
    gateway.responses = [fake, fake, fake]
    lessons = {lesson["key"]: lesson for lesson in static_lessons()}
    prior_question = _question_text(lessons["problem:address"]["question"]).strip()[:300]
    first = service.answer(actor, ask(page, prior_question), key())
    followup = ask(page, "这一步为什么要这样判断？", conversation_id=first["conversation_id"])
    prepared = service._prepare_retrieval(actor, followup)
    assert prepared is not None and "problem:address" in prepared.keys
    service.answer(actor, followup, key())
    switched = _question_text(lessons["essential:mailbox-types"]["question"]).strip()
    service.answer(actor, ask(page, switched, conversation_id=first["conversation_id"]), key())
    assert recording.queries[-1] == switched


@pytest.mark.skipif(not MODEL_DIR, reason="local BGE fixture is optional")
def test_anchored_followup_retains_the_page_and_retrieves_the_switched_topic(setup_agent):
    import torch

    service, actor, original_page, gateway = setup_agent
    service.settings.global_qa_contextual_followup_enabled = True
    service.settings.school_final_bank_enabled = True
    service.settings.school_final_bank_sha256 = BANK_SHA256
    service.settings.school_final_course_id = original_page.course_id
    page = AgentPage(
        course_id=original_page.course_id, path_type="final_review", school_topic="problem:address"
    )
    service.consent(actor, page, NOTICE_SHA256, True)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    assert MODEL_DIR is not None
    service.retriever = ScopedHybridRetriever(
        LocalSemanticModel(Path(MODEL_DIR), "bge-small-zh-v1.5", device=device),
        minimum_similarity=0.50,
    )
    lessons = {lesson["key"]: lesson for lesson in static_lessons()}
    switched_question = _question_text(lessons["problem:pipeline"]["question"]).strip()[:300]
    gateway.responses = [response(), response()]
    first = service.answer(actor, ask(page, switched_question), key())
    followup = ask(page, "这一步为什么要这样判断？", conversation_id=first["conversation_id"])
    prepared = service._prepare_retrieval(actor, followup)
    assert prepared is not None
    assert prepared.keys == ("problem:address", "problem:pipeline")
    service.answer(actor, followup, key())


@pytest.mark.skipif(not MODEL_DIR, reason="local BGE fixture is optional")
def test_keyword_response_after_neutral_clarification_retrieves_prior_topic(setup_agent):
    import torch

    service, actor, original_page, gateway = setup_agent
    service.settings.global_qa_contextual_followup_enabled = False
    service.settings.school_final_bank_enabled = True
    service.settings.school_final_bank_sha256 = BANK_SHA256
    service.settings.school_final_course_id = original_page.course_id
    page = AgentPage(
        course_id=original_page.course_id, path_type="final_review", school_topic="problem:address"
    )
    service.consent(actor, page, NOTICE_SHA256, True)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    assert MODEL_DIR is not None
    service.retriever = ScopedHybridRetriever(
        LocalSemanticModel(Path(MODEL_DIR), "bge-small-zh-v1.5", device=device),
        minimum_similarity=0.50,
    )
    prior = json.loads(response().text)
    prior["paragraphs"] = [{"kind": "supplement", "text": "互斥、请求与保持、不可剥夺和循环等待。",
                             "evidence_ids": []}]
    ambiguous = json.loads(response().text)
    ambiguous["paragraphs"] = [{"kind": "clarification", "text": "是分页还是分段？",
                                 "evidence_ids": []}]
    gateway.responses = [
        replace(response(), text=json.dumps(prior, ensure_ascii=False)),
        replace(response(), text=json.dumps(ambiguous, ensure_ascii=False)),
        response(),
    ]
    first = service.answer(actor, ask(page, "死锁的四个必要条件是什么？"), key())
    clarification = service.answer(
        actor, ask(page, "这一步为什么要这样判断？", conversation_id=first["conversation_id"]),
        key(),
    )
    assert clarification["paragraphs"][0]["text"] == FOLLOWUP_CLARIFICATION
    new_topic = ask(page, "分页", conversation_id=first["conversation_id"])
    switched = service._prepare_retrieval(actor, new_topic)
    assert switched is not None and switched.query_history_ref is None
    keyword = ask(page, "不可剥夺", conversation_id=first["conversation_id"])
    prepared = service._prepare_retrieval(actor, keyword)
    assert prepared is not None and prepared.query_history_ref is not None
    assert prepared.keys == ("problem:address", "essential:deadlock-basics")
    result = service.answer(actor, keyword, key())
    assert result["paragraphs"]
