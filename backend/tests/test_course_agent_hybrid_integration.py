from __future__ import annotations

import pytest
from sqlalchemy import func, select
from test_course_agent_service import ask, key
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import KnowledgePoint, UserRole
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa.course_agent_contract import AgentPage
from os_agent_system.modules.qa.course_agent_hybrid import (
    ScopedHybridRetriever,
    UnavailableRetriever,
)
from os_agent_system.modules.qa.local_semantic_model import LazyLocalSemanticModel


class Encoder:
    def __init__(self, on_query=None) -> None:
        self.documents: list[str] = []
        self.on_query = on_query

    def encode(self, texts, *, query=False, batch_size=8):
        if query:
            if self.on_query:
                self.on_query()
        else:
            self.documents.extend(texts)
        return [(1.0, 0.0)] * len(texts)


def test_hybrid_answer_uses_only_approved_stage_content(setup_agent) -> None:
    service, actor, page, gateway = setup_agent
    encoder = Encoder()
    service.retriever = ScopedHybridRetriever(encoder, minimum_similarity=0.1)
    answer = service.answer(actor, ask(page), key())
    assert answer["citations"]
    assert len(gateway.requests) == 2
    assert any("KP-01-001" in text for text in encoder.documents)
    assert all("KP-99-001" not in text for text in encoder.documents)


def test_role_revoked_during_local_retrieval_stops_before_model(
    setup_agent, database: Database
) -> None:
    service, actor, page, gateway = setup_agent

    def revoke() -> None:
        # This write succeeds because inference is outside the database transaction.
        with database.session_factory.begin() as session:
            role = session.scalar(select(UserRole).where(UserRole.user_id == actor.user_id))
            role.scope_id = "another-course"

    service.retriever = ScopedHybridRetriever(Encoder(on_query=revoke), minimum_similarity=0.1)
    with pytest.raises(CourseAgentError, match="role_scope_required"):
        service.answer(actor, ask(page), key())
    assert gateway.requests == []


def test_hybrid_school_path_keeps_current_lesson_and_two_item_limit(setup_agent) -> None:
    service, actor, page, gateway = setup_agent
    service.settings.school_final_bank_enabled = True
    service.settings.school_final_bank_sha256 = BANK_SHA256
    service.settings.school_final_course_id = page.course_id
    encoder = Encoder()
    service.retriever = ScopedHybridRetriever(encoder, minimum_similarity=0.1)
    school_page = AgentPage(
        course_id=page.course_id, path_type="final_review", school_topic="essential:os-functions"
    )
    prepared = service._prepare_retrieval(actor, ask(school_page))
    assert prepared is not None
    assert prepared.keys[0] == "essential:os-functions" and len(prepared.keys) <= 2
    result = service.answer(actor, ask(school_page), key())
    assert result["citations"]
    assert encoder.documents
    assert len(gateway.requests) == 2


def test_changed_course_content_invalidates_prepared_retrieval(
    setup_agent, database: Database
) -> None:
    service, actor, page, gateway = setup_agent

    def change_content() -> None:
        with database.session_factory.begin() as session:
            point = session.scalar(
                select(KnowledgePoint).where(KnowledgePoint.source_id == page.point_source_id)
            )
            point.learning_objective = "changed fixture content"

    service.retriever = ScopedHybridRetriever(
        Encoder(on_query=change_content), minimum_similarity=0.1
    )
    with pytest.raises(CourseAgentError, match="content_generation_changed"):
        service.answer(actor, ask(page), key())
    assert gateway.requests == []
    with database.session_factory() as session:
        count = select(func.count(AiInteraction.id)).where(
            AiInteraction.purpose == "global_agent_turn"
        )
        assert session.scalar(count) == 0


@pytest.mark.parametrize("failure", [RuntimeError, AssertionError, TypeError])
def test_model_failure_does_not_silently_fall_back_or_call_provider(
    setup_agent, failure
) -> None:
    service, actor, page, gateway = setup_agent

    class BrokenEncoder(Encoder):
        def encode(self, texts, *, query=False, batch_size=8):
            raise failure("offline model unavailable")

    service.retriever = ScopedHybridRetriever(BrokenEncoder(), minimum_similarity=0.1)
    with pytest.raises(CourseAgentError, match="temporarily_unavailable"):
        service.answer(actor, ask(page), key())
    assert gateway.requests == []


def test_malformed_model_receipt_maps_to_503_before_provider(setup_agent, tmp_path) -> None:
    service, actor, page, gateway = setup_agent
    (tmp_path / "download-receipt.json").write_text("[]")
    service.retriever = ScopedHybridRetriever(
        LazyLocalSemanticModel(tmp_path, "bge-small-zh-v1.5", device="cpu"),
        minimum_similarity=0.1,
    )
    with pytest.raises(CourseAgentError, match="temporarily_unavailable") as error:
        service.answer(actor, ask(page), key())
    assert error.value.status == 503 and gateway.requests == []


def test_completed_answer_replays_without_retrieval_but_still_checks_identity_and_request(
    setup_agent, database: Database
) -> None:
    service, actor, page, gateway = setup_agent
    service.retriever = ScopedHybridRetriever(Encoder(), minimum_similarity=0.1)
    request_id = key()
    saved = service.answer(actor, ask(page), request_id)
    service.retriever = UnavailableRetriever()
    assert service.answer(actor, ask(page), request_id) == saved
    assert len(gateway.requests) == 2
    with pytest.raises(CourseAgentError, match="client_request_id_conflict"):
        service.answer(actor, ask(page, "different question"), request_id)
    with database.session_factory.begin() as session:
        role = session.scalar(select(UserRole).where(UserRole.user_id == actor.user_id))
        role.scope_id = "another-course"
    with pytest.raises(CourseAgentError, match="role_scope_required"):
        service.answer(actor, ask(page), request_id)
