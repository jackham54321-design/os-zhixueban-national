# Chinese punctuation below is intentional test input.
# ruff: noqa: RUF001
from __future__ import annotations

from dataclasses import replace

import pytest
from sqlalchemy import func, select
from test_course_agent_service import ask, key, response
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import KnowledgePoint, KnowledgeRelation
from os_agent_system.modules.learning.school_final_bank import BANK_SHA256
from os_agent_system.modules.qa.course_agent_authority import (
    CourseAgentError,
    require_agent_authority,
)
from os_agent_system.modules.qa.course_agent_contract import AgentPage
from os_agent_system.modules.qa.course_agent_graph import load_course_graph, load_school_graph
from os_agent_system.modules.qa.course_agent_retrieval import (
    PreparedSelection,
    RetrievalDocument,
    scope_fingerprint,
    text_sha256,
)
from os_agent_system.modules.qa.course_agent_service import TURN


class FirstSourceRetriever:
    def __init__(self, callback=None) -> None:
        self.callback = callback

    def prepare(self, query, documents, *, scope, current=None, limit=3):
        if self.callback:
            self.callback()
        return PreparedSelection(
            scope_fingerprint(documents, scope),
            text_sha256(query),
            (current or documents[0].key,),
        )


@pytest.fixture
def graph_agent(setup_agent, database: Database):
    service, actor, page, gateway = setup_agent
    service.settings.global_qa_graph_enabled = True
    service.retriever = FirstSourceRetriever()
    with database.session_factory.begin() as session:
        points = {
            point.source_id: point
            for point in session.scalars(
                select(KnowledgePoint).where(
                    KnowledgePoint.content_version_id == page.content_version_id
                )
            )
        }
        session.add(
            KnowledgeRelation(
                content_version_id=page.content_version_id,
                source_id="GRAPH-APPROVED",
                from_knowledge_point_id=points["KP-01-002"].id,
                to_knowledge_point_id=points["KP-01-001"].id,
                relation_type="formal",
                review_status="approved",
                confidence=1,
            )
        )
        session.add(
            KnowledgeRelation(
                content_version_id=page.content_version_id,
                source_id="GRAPH-OUTSIDE-STAGE",
                from_knowledge_point_id=points["KP-99-001"].id,
                to_knowledge_point_id=points["KP-01-001"].id,
                relation_type="formal",
                review_status="approved",
                confidence=1,
            )
        )
    return service, actor, page, gateway


def revoke(database: Database) -> None:
    with database.session_factory.begin() as session:
        relation = session.scalar(
            select(KnowledgeRelation).where(KnowledgeRelation.source_id == "GRAPH-APPROVED")
        )
        relation.review_status = "pending"


def test_graph_is_on_the_real_service_path_and_keeps_exact_source_citations(
    graph_agent, database
) -> None:
    service, actor, page, gateway = graph_agent
    request = ask(page, "先学哪些前置知识？")
    prepared = service._prepare_retrieval(actor, request)
    assert prepared.keys == ("KP-01-001",)
    assert prepared.graph_paths == (("KP-01-001", "GRAPH-APPROVED", "KP-01-002"),)
    result = service.answer(actor, request, key())
    assert result["citations"]
    assert all(item["url"].startswith("/learn/points/") for item in result["citations"])
    assert "KP-99-001" not in gateway.requests[0].input_text
    with database.session_factory() as session:
        turn = session.scalar(select(AiInteraction).where(AiInteraction.purpose == TURN))
        snapshot = turn.structured_output["retrieval_snapshot"]
        assert (
            snapshot["version"] == 4
        )  # Earlier verifiers reject, rather than ignore, graph proofs.
        assert snapshot["graph"]["fingerprint"] == prepared.graph_fingerprint
        assert snapshot["keys"] == list(prepared.keys) and snapshot["seal"]


def test_revoked_relation_during_retrieval_stops_before_paid_call_and_turn_write(
    graph_agent, database
) -> None:
    service, actor, page, gateway = graph_agent
    service.retriever = FirstSourceRetriever(lambda: revoke(database))
    with pytest.raises(CourseAgentError, match="content_generation_changed"):
        service.answer(actor, ask(page, "先学哪些前置知识？"), key())
    assert gateway.requests == []
    with database.session_factory() as session:
        assert (
            session.scalar(
                select(func.count(AiInteraction.id)).where(AiInteraction.purpose == TURN)
            )
            == 0
        )


def test_graph_loader_excludes_unapproved_and_out_of_scope_intermediates(
    graph_agent, database
) -> None:
    service, actor, page, _ = graph_agent
    revoke(database)
    with database.session_factory.begin() as session:
        authority = require_agent_authority(session, actor, service.settings, page)
        _, _, _, _, candidates = service._retrieval_inputs(session, authority, ask(page))
        graph = load_course_graph(session, authority.version, candidates)
        assert {node.key for node in graph.nodes} == {"KP-01-001", "KP-01-002"}
        assert graph.edges == ()


def test_scope_forgery_at_graph_projection_is_rejected(graph_agent, database) -> None:
    service, actor, page, _ = graph_agent
    with database.session_factory.begin() as session:
        authority = require_agent_authority(session, actor, service.settings, page)
        _, _, _, _, candidates = service._retrieval_inputs(session, authority, ask(page))
        point, stage, document = candidates[0]
        candidates[0] = (point, stage, replace(document, key="forged-key"))
        with pytest.raises(ValueError, match="graph_scope_invalid"):
            load_course_graph(session, authority.version, candidates)


@pytest.mark.parametrize("malformed_version", [[], {}])
def test_malformed_snapshot_version_keeps_history_readable_without_new_excerpts(
    graph_agent, database, malformed_version
) -> None:
    service, actor, page, _ = graph_agent
    answer = service.answer(actor, ask(page, "前置知识有哪些？"), key())
    with database.session_factory.begin() as session:
        turn = session.scalar(select(AiInteraction).where(AiInteraction.purpose == TURN))
        data = dict(turn.structured_output)
        data["retrieval_snapshot"] = {
            **data["retrieval_snapshot"],
            "version": malformed_version,
        }
        turn.structured_output = data
    history = service.conversation(actor, page, answer["conversation_id"])
    assert history["turns"][0]["response"]["paragraphs"] == answer["paragraphs"]
    assert all("excerpt" not in item for item in history["turns"][0]["response"]["citations"])


def test_existing_hybrid_history_remains_readable_when_graph_is_enabled(graph_agent) -> None:
    service, actor, page, _ = graph_agent
    service.settings.global_qa_graph_enabled = False
    old = service.answer(actor, ask(page), key())
    service.settings.global_qa_graph_enabled = True
    saved = service.conversation(actor, page, old["conversation_id"])
    assert saved["turns"][0]["response"]["paragraphs"] == old["paragraphs"]
    assert saved["turns"][0]["response"]["citations"] == old["citations"]


def test_legacy_v3_proof_is_read_without_reinterpreting_it_as_new_relation_evidence(
    graph_agent, database
) -> None:
    from os_agent_system.modules.qa.course_agent_graph import expand_graph_selection, graph_snapshot

    service, actor, page, _ = graph_agent
    request = ask(page, "先学哪些前置知识？")
    service.settings.global_qa_graph_enabled = False
    answer = service.answer(actor, request, key())
    with database.session_factory.begin() as session:
        authority = require_agent_authority(session, actor, service.settings, page)
        documents, scope, current, limit, candidates = service._retrieval_inputs(
            session, authority, request
        )
        base = service.retriever.prepare(request.message, documents, scope=scope, current=current)
        legacy = expand_graph_selection(
            base,
            service._retrieval_graph(session, authority, candidates),
            request.message,
            limit=limit,
            documents=documents,
        )
        context = service._course_context(
            session, actor, authority, request, legacy.keys, candidates
        )
        turn = session.get(AiInteraction, answer["turn_id"])
        data = dict(turn.structured_output)
        snapshot = dict(data["retrieval_snapshot"])
        snapshot.update(
            version=3,
            keys=list(legacy.keys),
            graph=graph_snapshot(legacy),
            context_digest=service._context_digest(context),
        )
        snapshot.pop("seal")
        snapshot["seal"] = service._digest(snapshot)
        data["retrieval_snapshot"] = snapshot
        turn.structured_output = data
    service.settings.global_qa_graph_enabled = True
    # The newly generated allowlist digest still describes the pre-expansion
    # context. A mixed snapshot must not expose newly reconstructed excerpts.
    mixed = service.conversation(actor, page, answer["conversation_id"])
    assert mixed["turns"][0]["response"]["paragraphs"] == answer["paragraphs"]
    assert all("excerpt" not in item for item in mixed["turns"][0]["response"]["citations"])
    with database.session_factory.begin() as session:
        turn = session.get(AiInteraction, answer["turn_id"])
        data = dict(turn.structured_output)
        snapshot = dict(data["retrieval_snapshot"])
        # Prior-release snapshots did not contain the newer allowlist digest.
        snapshot.pop("answer_evidence_digest")
        snapshot["seal"] = service._digest({k: v for k, v in snapshot.items() if k != "seal"})
        turn.structured_output = {**data, "retrieval_snapshot": snapshot}
    saved = service.conversation(actor, page, answer["conversation_id"])
    assert saved["turns"][0]["response"]["paragraphs"] == answer["paragraphs"]
    assert saved["turns"][0]["response"]["citations"] == answer["citations"]


def test_disabled_graph_keeps_new_graph_history_but_rechecks_revoked_relations(
    graph_agent, database
) -> None:
    service, actor, page, _ = graph_agent
    answer = service.answer(actor, ask(page, "前置知识有哪些？"), key())
    service.settings.global_qa_graph_enabled = False
    before = service.conversation(actor, page, answer["conversation_id"])
    assert before["turns"][0]["response"]["citations"] == answer["citations"]
    revoke(database)
    after = service.conversation(actor, page, answer["conversation_id"])
    assert after["turns"][0]["response"]["paragraphs"] == answer["paragraphs"]
    assert all("excerpt" not in item for item in after["turns"][0]["response"]["citations"])


def test_relation_revoked_after_provider_return_cannot_be_saved_as_a_valid_answer(
    graph_agent, database, monkeypatch
) -> None:
    service, actor, page, gateway = graph_agent
    original = gateway.generate

    def generate(request):
        result = original(request)
        if request.purpose != "global_course_memory":
            revoke(database)
        return result

    monkeypatch.setattr(gateway, "generate", generate)
    with pytest.raises(CourseAgentError, match="content_generation_changed"):
        service.answer(actor, ask(page, "前置知识有哪些？"), key())
    with database.session_factory() as session:
        turn = session.scalar(select(AiInteraction).where(AiInteraction.purpose == TURN))
        assert turn.processing_status != "completed"


def test_graph_requires_hybrid_and_cannot_bypass_formal_assessment_guard(graph_agent) -> None:
    service, actor, page, gateway = graph_agent
    service.retriever = None
    with pytest.raises(CourseAgentError, match="temporarily_unavailable"):
        service._prepare_retrieval(actor, ask(page, "先学哪些前置知识？"))
    service.retriever = FirstSourceRetriever()
    with pytest.raises(CourseAgentError, match="assessment_hints_only"):
        service.answer(
            actor,
            ask(
                page.model_copy(update={"formal_assessment": True}),
                "前置关系和完整答案",
                explanation="full",
            ),
            key(),
        )
    assert gateway.requests == []


def test_school_graph_uses_authored_review_links_with_the_existing_two_topic_budget(
    graph_agent,
) -> None:
    service, actor, page, gateway = graph_agent
    service.settings.school_final_bank_enabled = True
    service.settings.school_final_bank_sha256 = BANK_SHA256
    service.settings.school_final_course_id = page.course_id
    school_page = AgentPage(
        course_id=page.course_id,
        path_type="final_review",
        school_topic="essential:deadlock-handling",
    )
    request = ask(school_page, "死锁处理和死锁产生条件有什么关系？")
    prepared = service._prepare_retrieval(actor, request)
    assert prepared.keys == ("essential:deadlock-handling",)
    assert prepared.graph_fingerprint is None
    request = ask(school_page, "按本课回看安排，先回看哪一页？")
    prepared = service._prepare_retrieval(actor, request)
    assert prepared.keys == ("essential:deadlock-handling",)
    assert prepared.graph_paths[0][-1] == "essential:deadlock-basics"
    gateway.responses = [response()]
    assert service.answer(actor, request, key())["citations"]
    with pytest.raises(ValueError, match="graph_scope_invalid"):
        load_school_graph([RetrievalDocument("unknown", "text")])
