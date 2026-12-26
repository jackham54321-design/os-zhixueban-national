from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_qa_api import ScriptedGateway, _candidate, _post, _response

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    KnowledgePoint,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    StageBlueprint,
)

STAGE_PEER_MARKER = "STAGE-PEER-UNIQUE-MARKER-4c11"
OUT_OF_STAGE_MARKER = "OUT-OF-STAGE-UNIQUE-MARKER-8d22"


def _seed_scoped_explanations(
    database: Database,
    seeded_ids: dict[str, str],
    *,
    attach_orphan_to_new_stage: bool = False,
) -> None:
    with database.session_factory.begin() as session:
        points = {
            point.source_id: point
            for point in session.scalars(select(KnowledgePoint))
        }
        points["KP-01-001"].name = "进程状态"
        points["KP-01-002"].name = "上下文切换"
        points["KP-99-001"].name = "磁盘调度"
        session.add_all(
            [
                LayeredContent(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="LC-QA4-001",
                    knowledge_point_id=points["KP-01-001"].id,
                    beginner_explanation="进程状态描述进程当前处于什么运行情形。",
                    review_status="approved",
                ),
                LayeredContent(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="LC-QA4-002",
                    knowledge_point_id=points["KP-01-002"].id,
                    beginner_explanation=STAGE_PEER_MARKER,
                    review_status="approved",
                ),
                LayeredContent(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="LC-QA4-099",
                    knowledge_point_id=points["KP-99-001"].id,
                    beginner_explanation=OUT_OF_STAGE_MARKER,
                    review_status="approved",
                ),
            ]
        )
        if attach_orphan_to_new_stage:
            stage = LearningStage(
                content_version_id=seeded_ids["content_version_id"],
                source_id="STG-99-1",
                stage_order=99,
                chapter_order=9,
                chapter="磁盘管理",
                difficulty_level="基础",
                objective="认识磁盘调度",
                pass_condition="得分达到 80%",
                failure_action="进入补弱",
                parameter_status="approved",
            )
            session.add(stage)
            session.flush()
            session.add_all(
                [
                    LearningStageKnowledgePoint(
                        content_version_id=seeded_ids["content_version_id"],
                        stage_id=stage.id,
                        knowledge_point_id=points["KP-99-001"].id,
                        position=1,
                    ),
                    StageBlueprint(
                        content_version_id=seeded_ids["content_version_id"],
                        source_id="TB-99-1",
                        stage_id=stage.id,
                        question_count=1,
                        pass_line=0.8,
                        retest_opportunities=2,
                        available_question_count=1,
                        parameter_status="approved",
                    ),
                ]
            )


def test_qa4_includes_other_approved_points_in_the_same_stage(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_scoped_explanations(database, seeded_ids)
    gateway = ScriptedGateway([_response(_candidate("answered"))])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        question="什么是上下文切换?",
        request_id="qa:00000000-0000-4000-8000-000000000901",
    )

    assert response.status_code == 200
    prompt = gateway.requests[0].input_text
    assert STAGE_PEER_MARKER in prompt
    assert OUT_OF_STAGE_MARKER not in prompt


def test_qa4_blocks_exclusive_out_of_stage_questions_without_model(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_scoped_explanations(database, seeded_ids)
    gateway = ScriptedGateway([_response()])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        question="磁盘调度是什么?",
        request_id="qa:00000000-0000-4000-8000-000000000902",
    )

    assert response.status_code == 200
    assert response.json()["result"] == "blocked"
    assert gateway.requests == []
    assert OUT_OF_STAGE_MARKER not in (response.json()["boundary_message"] or "")


def test_qa5_can_use_approved_points_from_other_stages(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _seed_scoped_explanations(
        database,
        seeded_ids,
        attach_orphan_to_new_stage=True,
    )
    gateway = ScriptedGateway([_response(_candidate("answered"))])
    client.app.state.model_gateway = gateway

    response = _post(
        client,
        seeded_ids,
        question="磁盘调度是什么?",
        request_id="qa:00000000-0000-4000-8000-000000000903",
    )

    assert response.status_code == 200
    assert response.json()["result"] == "answered"
    prompt = gateway.requests[0].input_text
    assert OUT_OF_STAGE_MARKER in prompt
