import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from conftest import FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER, FIXTURE_TOKEN, seeded_ids
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, delete, event, select, text
from sqlalchemy.engine import make_url
from test_learning_model_grading import (
    FakeModelGateway,
    _attempt_rubric_assembly,
    _prepare_rubric_question,
)

from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION, Settings
from os_agent_system.core.database import Base, Database
from os_agent_system.main import create_app
from os_agent_system.modules.content.models import Question, QuestionKnowledgePoint, UserRole
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_BLUEPRINT_SOURCE_ID,
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
)
from os_agent_system.modules.learning.models import (
    LearningSession,
    MasteryState,
    QuestionAttempt,
    StageAttempt,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("withdraw_role", [False, True])
def test_actual_runtime_rubric_claim_and_deferred_paper_evidence(withdraw_role):
    raw = os.environ.get("OS_AGENT_POSTGRES_TEST_URL")
    if raw is None:
        pytest.skip("private PostgreSQL fixture required")
    url = make_url(raw)
    if not str(url.query.get("host", "")).startswith("/tmp/os-fix-pg-"):
        pytest.skip("requires fresh owned os-fix-pg fixture")
    name = "fix_learning_" + uuid4().hex[:12]
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    owner = Database(url.set(database=name))
    Base.metadata.create_all(owner.engine)
    ids = seeded_ids.__wrapped__(owner)
    _prepare_rubric_question(owner, ids)
    with owner.engine.begin() as connection:
        connection.execute(
            text("CREATE TABLE alembic_version(version_num varchar(32) PRIMARY KEY)")
        )
        connection.execute(
            text("INSERT INTO alembic_version VALUES (:head)"), {"head": EXPECTED_ALEMBIC_REVISION}
        )
    subprocess.run(
        [
            "/opt/homebrew/opt/postgresql@17/bin/psql",
            "-h",
            str(url.query["host"]),
            "-p",
            str(url.query["port"]),
            "-U",
            str(url.username),
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-d",
            name,
            "-f",
            str(ROOT / "infra/postgres/least-privilege.sql"),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    runtime = Database(url.set(database=name))

    @event.listens_for(runtime.engine, "begin")
    def actual_runtime(connection):
        connection.exec_driver_sql("SET LOCAL ROLE os_agent_runtime")

    settings = Settings(
        environment="test",
        database_url=runtime.engine.url.render_as_string(),
        model_provider="disabled",
        auth_token_pepper=SecretStr(FIXTURE_PEPPER),
        pilot_consent_policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        beginner_stage_source_ids=["STG-01-1"],
        final_review_stage_source_ids=["STG-01-1"],
        final_review_anchor_stage_source_ids=["STG-01-1"],
    )
    try:
        with TestClient(create_app(settings=settings, database=runtime)) as client:
            client.headers["Authorization"] = f"Bearer {FIXTURE_TOKEN}"
            session_id, code, assembled = _attempt_rubric_assembly(client, ids)
            assert code == 200
            gateway = FakeModelGateway('{"score":0.8,"review_required":false,"feedback_codes":[]}')
            client.app.state.model_gateway = gateway
            body = {
                "client_event_id": "x" * 120,
                "stage_attempt_id": assembled["stage_attempt_id"],
                "question_source_id": "Q-0001",
                "response": "进程是动态执行过程。",
            }
            endpoint = f"/api/v1/learning/sessions/{session_id}/attempts"
            overlap = []

            def while_model_runs():
                overlap.append(client.post(endpoint, json=body))
                if withdraw_role:
                    with owner.session_factory.begin() as db:
                        user_id = db.scalar(
                            select(AccessToken.user_id).where(AccessToken.label == "pytest")
                        )
                        db.execute(delete(UserRole).where(UserRole.user_id == user_id))

            gateway.on_generate = while_model_runs
            submitted = client.post(endpoint, json=body)
            if withdraw_role:
                assert submitted.status_code == 403, submitted.text
                with owner.session_factory() as db:
                    assert db.scalar(select(QuestionAttempt.id)) is None
                    assert db.scalar(select(MasteryState.id)) is None
                assert len(gateway.requests) == 1
                return
            assert submitted.status_code == 201, submitted.text
            assert overlap[0].status_code == 409
            assert client.post(endpoint, json=body).json()["id"] == submitted.json()["id"]
            assert len(gateway.requests) == 1
            gateway.on_generate = None
            with owner.session_factory.begin() as db:
                first_point = db.scalar(
                    select(QuestionKnowledgePoint.knowledge_point_id)
                    .join(Question)
                    .where(Question.source_id == "Q-0001")
                )
                second_mapping = db.scalar(
                    select(QuestionKnowledgePoint)
                    .join(Question)
                    .where(Question.source_id == "Q-0002")
                )
                second_mapping.knowledge_point_id = first_point
                user_id = db.scalar(
                    select(AccessToken.user_id).where(AccessToken.label == "pytest")
                )
                existing_session = db.get(LearningSession, session_id)
                diagnostic = LearningSession(
                    user_id=user_id,
                    **ids,
                    course_path_binding_id=existing_session.course_path_binding_id,
                    stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                )
                db.add(diagnostic)
                db.flush()
                paper = StageAttempt(
                    session_id=diagnostic.id,
                    user_id=user_id,
                    **ids,
                    course_path_binding_id=diagnostic.course_path_binding_id,
                    path_type="final_review",
                    stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                    blueprint_source_id=FINAL_REVIEW_BLUEPRINT_SOURCE_ID,
                    attempt_number=1,
                    random_seed=1,
                    question_source_ids=["Q-0001", "Q-0002"],
                    composition_snapshot={},
                )
                db.add(paper)
                db.flush()
                diag_id, paper_id = diagnostic.id, paper.id
                before = [
                    (m.knowledge_point_source_id, m.mastery, m.evidence_count)
                    for m in db.scalars(select(MasteryState))
                ]
            diag_endpoint = f"/api/v1/learning/sessions/{diag_id}/attempts"
            for source, answer in [("Q-0001", "进程是动态执行过程。"), ("Q-0002", "C")]:
                hidden = client.post(
                    diag_endpoint,
                    json={
                        "client_event_id": source,
                        "stage_attempt_id": paper_id,
                        "question_source_id": source,
                        "response": answer,
                    },
                )
                assert hidden.status_code == 201, hidden.text
                assert hidden.json()["score"] is None and hidden.json()["mastery"] == []
            with owner.session_factory() as db:
                assert before == [
                    (m.knowledge_point_source_id, m.mastery, m.evidence_count)
                    for m in db.scalars(select(MasteryState))
                ]
            evaluated = client.post(
                "/api/v1/stages/evaluate",
                json={"session_id": diag_id, "stage_attempt_id": paper_id},
            )
            assert evaluated.status_code == 200, evaluated.text
            assert (
                client.post(
                    "/api/v1/stages/evaluate",
                    json={"session_id": diag_id, "stage_attempt_id": paper_id},
                ).status_code
                == 200
            )
            with owner.session_factory() as db:
                counts = {
                    m.knowledge_point_source_id: m.evidence_count
                    for m in db.scalars(select(MasteryState))
                }
                assert counts == {"KP-01-001": 3}
    finally:
        runtime.engine.dispose()
        owner.engine.dispose()
