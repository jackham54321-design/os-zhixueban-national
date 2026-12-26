"""Graph retrieval with the actual unprivileged PostgreSQL application role."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_course_agent_graph_integration import FirstSourceRetriever
from test_course_agent_postgres import native as native
from test_course_agent_service import ask, key
from test_exam_training_postgres_integration import pg as pg
from test_school_final_production_postgres import school as school

from os_agent_system.modules.content.models import (
    KnowledgePoint,
    KnowledgeRelation,
    LearningStage,
    LearningStageKnowledgePoint,
)
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError


@pytest.fixture
def native_graph(native):
    service, actor, page, gateway, actors = native
    with actors["pg"]["admin"].session_factory.begin() as session:
        stage = session.scalar(
            select(LearningStage).where(
                LearningStage.content_version_id == page.content_version_id,
                LearningStage.source_id == "STG-01-1",
            )
        )
        points = [
            KnowledgePoint(
                content_version_id=page.content_version_id,
                source_id=f"GRAPH-PG-{i}",
                chapter_order=1,
                chapter="fixture",
                node_type="knowledge_point",
                name=f"Graph fixture point {i}",
                learning_objective=f"Graph fixture {i}",
                review_status="approved",
            )
            for i in (1, 2)
        ]
        session.add_all(points)
        session.flush()
        for index, point in enumerate(points):
            session.add(
                LearningStageKnowledgePoint(
                    content_version_id=page.content_version_id,
                    stage_id=stage.id,
                    knowledge_point_id=point.id,
                    position=index,
                )
            )
        relation = KnowledgeRelation(
            content_version_id=page.content_version_id,
            source_id="GRAPH-PG-REL",
            from_knowledge_point_id=points[0].id,
            to_knowledge_point_id=points[1].id,
            relation_type="formal",
            review_status="approved",
            confidence=1,
        )
        session.add(relation)
        session.flush()
        relation_id = relation.id
    service.settings.global_qa_graph_enabled = True
    service.retriever = FirstSourceRetriever()
    page = page.model_copy(
        update={
            "path_type": "beginner",
            "school_topic": None,
            "point_source_id": "GRAPH-PG-2",
            "stage_source_id": "STG-01-1",
        }
    )
    return service, actor, page, gateway, actors, relation_id


def test_graph_real_runtime_role_reads_reviewed_edges_without_displacing_sources(native_graph):
    service, actor, page, gateway, _actors, _ = native_graph
    request = ask(page, "先学哪些前置知识")
    prepared = service._prepare_retrieval(actor, request)
    assert prepared.keys == ("GRAPH-PG-2",)
    assert prepared.graph_paths == (("GRAPH-PG-2", "GRAPH-PG-REL", "GRAPH-PG-1"),)
    answer = service.answer(actor, request, key())
    assert answer["citations"] and len(gateway.requests) == 2
    service.settings.global_qa_graph_enabled = False
    saved = service.conversation(actor, page, answer["conversation_id"])
    assert saved["turns"][0]["response"]["citations"] == answer["citations"]


def test_graph_real_postgres_rechecks_relation_review_after_transaction_closes(native_graph):
    service, actor, page, gateway, actors, relation_id = native_graph

    def revoke():
        with actors["pg"]["admin"].session_factory.begin() as session:
            session.get(KnowledgeRelation, relation_id).review_status = "pending"

    service.retriever = FirstSourceRetriever(revoke)
    with pytest.raises(CourseAgentError, match="content_generation_changed"):
        service.answer(actor, ask(page, "有哪些前置知识"), key())
    assert gateway.requests == []
