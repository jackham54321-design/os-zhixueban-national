from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.engine import make_url

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.main import create_app
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    Role,
    StageBlueprint,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.inheritance_rechecks import (
    cancel_uncompleted_rechecks_for_superseded_disposition,
)
from os_agent_system.modules.learning.models import MasteryState
from os_agent_system.modules.pilot.models import PilotConsentEvent

POSTGRES_TEST_URL_ENV = "OS_AGENT_POSTGRES_TEST_URL"
TEST_PEPPER = "postgres-mastery-pepper-0123456789abcdef"
CONSENT_DOCUMENT = (
    Path(__file__).resolve().parents[2] / "config/pilot-consent.template.md"
)


def _runtime_role_url(admin_url: str) -> str:
    return str(
        make_url(admin_url).update_query_dict(
            {"options": "-c role=os_agent_runtime"}
        )
    )


def test_concurrent_first_mastery_updates_serialize_on_enrollment(
    request: pytest.FixtureRequest,
) -> None:
    admin_url = os.environ.get(POSTGRES_TEST_URL_ENV)
    if not admin_url:
        pytest.skip(f"{POSTGRES_TEST_URL_ENV} is not configured")
    suffix = uuid4().hex[:12].upper()
    tokens = (
        f"osa_pg_mastery_{uuid4().hex}{uuid4().hex}",
        f"osa_pg_mastery_{uuid4().hex}{uuid4().hex}",
    )
    consent_sha256 = hashlib.sha256(CONSENT_DOCUMENT.read_bytes()).hexdigest()
    admin_database = Database(admin_url)
    request.addfinalizer(admin_database.engine.dispose)

    with admin_database.session_factory.begin() as session:
        student_role = session.scalar(select(Role).where(Role.code == "student"))
        if student_role is None:
            student_role = Role(code="student", name="学生")
            session.add(student_role)
            session.flush()
        user = User(display_name=f"PostgreSQL mastery {suffix}")
        course = Course(code=f"OS-PG-MASTERY-{suffix}", title="掌握度并发")
        version = ContentVersion(
            label=f"pg-mastery-{suffix}",
            workbook_sha256=hashlib.sha256(
                f"workbook:{suffix}".encode()
            ).hexdigest(),
            assets_sha256=hashlib.sha256(
                f"assets:{suffix}".encode()
            ).hexdigest(),
            source_workbook="/fixture/postgres-mastery.xlsx",
            source_assets="/fixture/postgres-mastery.assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([user, course, version])
        session.flush()
        course.current_content_version_id = version.id
        session.add(CoursePathContentBinding(
            course_id=course.id, content_version_id=version.id,
            path_type="course_current", status="active",
        ))
        point = KnowledgePoint(
            content_version_id=version.id,
            source_id=f"KP-PG-MASTERY-{suffix}",
            chapter_order=1,
            chapter="进程管理",
            learning_unit="并发控制",
            node_type="knowledge_point",
            name="共享掌握点",
            review_status="approved",
        )
        stages = [
            LearningStage(
                content_version_id=version.id,
                source_id=f"STG-PG-MASTERY-{suffix}-{index}",
                stage_order=index,
                chapter_order=1,
                chapter="进程管理",
                difficulty_level="基础",
                objective=f"并发阶段 {index}",
                pass_condition="得分达到 80%",
                failure_action="进入补弱",
                parameter_status="approved",
            )
            for index in (1, 2)
        ]
        questions = [
            Question(
                content_version_id=version.id,
                source_id=f"Q-PG-MASTERY-{suffix}-{index}",
                source_type="fixture",
                chapter="进程管理",
                question_type="single_choice",
                prompt=f"并发题 {index}",
                standard_answer="A",
                review_status="approved",
            )
            for index in (1, 2)
        ]
        session.add_all([point, *stages, *questions])
        session.flush()
        session.add_all(
            [
                UserRole(
                    user_id=user.id,
                    role_id=student_role.id,
                    scope_type="course",
                    scope_id=course.id,
                ),
                Enrollment(user_id=user.id, course_id=course.id),
                PilotConsentEvent(
                    user_id=user.id,
                    consent_version="pilot-consent-v1",
                    policy_sha256=consent_sha256,
                    decision="granted",
                    adult_confirmed=True,
                ),
                *[
                    AccessToken(
                        user_id=user.id,
                        label=f"pg-mastery-{suffix}-{index}",
                        token_digest=digest_access_token(token, TEST_PEPPER),
                        expires_at=datetime.now(UTC) + timedelta(hours=1),
                    )
                    for index, token in enumerate(tokens, start=1)
                ],
            ]
        )
        for index, (stage, question) in enumerate(
            zip(stages, questions, strict=True),
            start=1,
        ):
            session.add_all(
                [
                    LearningStageKnowledgePoint(
                        content_version_id=version.id,
                        stage_id=stage.id,
                        knowledge_point_id=point.id,
                        position=1,
                    ),
                    QuestionKnowledgePoint(
                        question_id=question.id,
                        knowledge_point_id=point.id,
                        is_primary=True,
                        weight=1.0,
                    ),
                    QuestionGovernance(
                        content_version_id=version.id,
                        question_id=question.id,
                        standardized_type="single_choice",
                        auto_score_eligibility="eligible",
                        source_governance_status="approved",
                        default_pool_eligible=True,
                    ),
                    StageBlueprint(
                        content_version_id=version.id,
                        source_id=f"BP-PG-MASTERY-{suffix}-{index}",
                        stage_id=stage.id,
                        question_count=1,
                        pass_line=0.8,
                        retest_opportunities=0,
                        available_question_count=1,
                        parameter_status="approved",
                    ),
                ]
            )
        user_id = user.id
        course_id = course.id
        version_id = version.id
        point_source_id = point.source_id
        stage_source_ids = [stage.source_id for stage in stages]

    runtime_databases = [
        Database(_runtime_role_url(admin_url)),
        Database(_runtime_role_url(admin_url)),
    ]
    for database in runtime_databases:
        request.addfinalizer(database.engine.dispose)
    settings = Settings(
        environment="test",
        database_url=str(runtime_databases[0].engine.url),
        cors_origins=["http://testserver"],
        model_provider="disabled",
        auth_token_pepper=SecretStr(TEST_PEPPER),
        pilot_consent_document_file=CONSENT_DOCUMENT,
        pilot_consent_policy_sha256=consent_sha256,
        beginner_stage_source_ids=stage_source_ids,
    )
    apps = [
        create_app(settings=settings, database=database)
        for database in runtime_databases
    ]
    barrier = Barrier(2)

    with TestClient(apps[0]) as first_client, TestClient(apps[1]) as second_client:
        clients = (first_client, second_client)
        stage_attempts: list[dict[str, object]] = []
        for index, client in enumerate(clients):
            client.headers["Authorization"] = f"Bearer {tokens[index]}"
            created = client.post(
                "/api/v1/learning/sessions",
                json={
                    "course_id": course_id,
                    "content_version_id": version_id,
                    "stage_source_id": stage_source_ids[index],
                },
            )
            assert created.status_code == 201
            assembled = client.post(
                "/api/v1/stages/assemble",
                json={
                    "session_id": created.json()["id"],
                    "stage_source_id": stage_source_ids[index],
                },
            )
            assert assembled.status_code == 200
            stage_attempts.append(
                {
                    "session_id": created.json()["id"],
                    **assembled.json(),
                }
            )

        def submit(index: int) -> tuple[int, dict[str, object]]:
            barrier.wait()
            stage_attempt = stage_attempts[index]
            response = clients[index].post(
                f"/api/v1/learning/sessions/{stage_attempt['session_id']}/attempts",
                json={
                    "client_event_id": f"mastery:{suffix}:{index}",
                    "stage_attempt_id": stage_attempt["stage_attempt_id"],
                    "question_source_id": stage_attempt["question_source_ids"][0],
                    "response": "A",
                },
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(submit, (0, 1)))

    assert [status for status, _ in results] == [201, 201], results
    with runtime_databases[0].session_factory.begin() as session:
        assert cancel_uncompleted_rechecks_for_superseded_disposition(
            session, superseded_disposition_id=f"missing-{suffix}", actor_user_id=user_id,
        ) == 0
    with admin_database.session_factory() as session:
        mastery = session.scalar(
            select(MasteryState).where(
                MasteryState.user_id == user_id,
                MasteryState.course_id == course_id,
                MasteryState.content_version_id == version_id,
                MasteryState.knowledge_point_source_id == point_source_id,
            )
        )
        assert mastery is not None
        assert mastery.evidence_count == 2
    admin_database.engine.dispose()
    for database in runtime_databases:
        database.engine.dispose()
