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
from sqlalchemy import func, select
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
    Role,
    StageBlueprint,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
)
from os_agent_system.modules.pilot.models import PilotConsentEvent

POSTGRES_TEST_URL_ENV = "OS_AGENT_POSTGRES_TEST_URL"
TEST_PEPPER = "postgres-position-pepper-0123456789abcdef"
CONSENT_DOCUMENT = (
    Path(__file__).resolve().parents[2] / "config/pilot-consent.template.md"
)


def _runtime_role_url(admin_url: str) -> str:
    return str(
        make_url(admin_url).update_query_dict(
            {"options": "-c role=os_agent_runtime"}
        )
    )


def test_concurrent_first_position_is_serialized_on_postgresql(
    request: pytest.FixtureRequest,
) -> None:
    admin_url = os.environ.get(POSTGRES_TEST_URL_ENV)
    if not admin_url:
        pytest.skip(f"{POSTGRES_TEST_URL_ENV} is not configured")
    suffix = uuid4().hex[:12].upper()
    tokens = (
        f"osa_pg_position_{uuid4().hex}{uuid4().hex}",
        f"osa_pg_position_{uuid4().hex}{uuid4().hex}",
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
        user = User(display_name=f"PostgreSQL position {suffix}")
        course = Course(code=f"OS-PG-{suffix}", title="PostgreSQL 位置竞态")
        version = ContentVersion(
            label=f"pg-position-{suffix}",
            workbook_sha256=hashlib.sha256(
                f"workbook:{suffix}".encode()
            ).hexdigest(),
            assets_sha256=hashlib.sha256(
                f"assets:{suffix}".encode()
            ).hexdigest(),
            source_workbook="/fixture/postgres-position.xlsx",
            source_assets="/fixture/postgres-position.assets",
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
                *(
                    AccessToken(
                        user_id=user.id,
                        label=f"pg-position-{suffix}-{index}",
                        token_digest=digest_access_token(token, TEST_PEPPER),
                        expires_at=datetime.now(UTC) + timedelta(hours=1),
                    )
                    for index, token in enumerate(tokens, start=1)
                ),
            ]
        )
        stage = LearningStage(
            content_version_id=version.id,
            source_id=f"STG-PG-{suffix}",
            stage_order=1,
            chapter_order=1,
            chapter="进程管理",
            difficulty_level="基础",
            objective="验证 PostgreSQL 首次位置并发",
            pass_condition="完成验证",
            failure_action="停止发布",
            parameter_status="approved",
        )
        points = [
            KnowledgePoint(
                content_version_id=version.id,
                source_id=f"KP-PG-{suffix}-{position}",
                chapter_order=1,
                chapter="进程管理",
                learning_unit="并发控制",
                node_type="knowledge_point",
                name=f"位置 {position}",
                review_status="approved",
            )
            for position in (1, 2)
        ]
        session.add_all([stage, *points])
        session.flush()
        blueprint = StageBlueprint(
            content_version_id=version.id,
            source_id=f"TB-PG-{suffix}",
            stage_id=stage.id,
            question_count=1,
            pass_line=0.8,
            retest_opportunities=0,
            available_question_count=2,
            parameter_status="approved",
        )
        stage_links = [
            LearningStageKnowledgePoint(
                content_version_id=version.id,
                stage_id=stage.id,
                knowledge_point_id=point.id,
                position=position,
            )
            for position, point in enumerate(points, start=1)
        ]
        session.add_all([blueprint, *stage_links])
        user_id = user.id
        course_id = course.id
        version_id = version.id
        stage_source_id = stage.source_id
        point_source_ids = [point.source_id for point in points]

    runtime_database = Database(_runtime_role_url(admin_url))
    second_runtime_database = Database(_runtime_role_url(admin_url))
    settings = Settings(
        environment="test",
        database_url=str(runtime_database.engine.url),
        cors_origins=["http://testserver"],
        model_provider="disabled",
        auth_token_pepper=SecretStr(TEST_PEPPER),
        pilot_consent_document_file=CONSENT_DOCUMENT,
        pilot_consent_policy_sha256=consent_sha256,
        beginner_stage_source_ids=[stage_source_id],
    )
    app = create_app(settings=settings, database=runtime_database)
    second_app = create_app(settings=settings, database=second_runtime_database)
    # Both apps include the same module-level routers. Build their effective
    # route contexts serially before issuing the intentionally concurrent
    # requests so this test measures database locking, not router construction.
    app.openapi()
    second_app.openapi()
    browser_session_id = str(uuid4())
    barrier = Barrier(2)

    def save_position(sequence: int) -> tuple[int, dict[str, object]]:
        barrier.wait()
        response = clients[sequence - 1].put(
            "/api/v1/learning/position",
            json={
                "course_id": course_id,
                "content_version_id": version_id,
                "path_type": "beginner",
                "stage_source_id": stage_source_id,
                "knowledge_point_source_id": point_source_ids[sequence - 1],
                "client_event_id": f"position:{browser_session_id}:{sequence}",
            },
        )
        return response.status_code, response.json()

    with TestClient(app) as first_client, TestClient(second_app) as second_client:
        clients = (first_client, second_client)
        first_client.headers["Authorization"] = f"Bearer {tokens[0]}"
        second_client.headers["Authorization"] = f"Bearer {tokens[1]}"
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(save_position, (1, 2)))

        replay_barrier = Barrier(2)

        def replay_same_position(index: int) -> tuple[int, dict[str, object]]:
            replay_barrier.wait()
            response = clients[index - 1].put(
                "/api/v1/learning/position",
                json={
                    "course_id": course_id,
                    "content_version_id": version_id,
                    "path_type": "beginner",
                    "stage_source_id": stage_source_id,
                    "knowledge_point_source_id": point_source_ids[1],
                    "client_event_id": (
                        f"position:{browser_session_id}:3"
                    ),
                },
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as executor:
            replay_results = list(executor.map(replay_same_position, (1, 2)))

        session_barrier = Barrier(2)

        def create_same_session(index: int) -> tuple[int, dict[str, object]]:
            session_barrier.wait()
            response = clients[index - 1].post(
                "/api/v1/learning/sessions",
                json={
                    "course_id": course_id,
                    "content_version_id": version_id,
                    "stage_source_id": stage_source_id,
                },
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=2) as executor:
            session_results = list(executor.map(create_same_session, (1, 2)))

    assert [status_code for status_code, _ in results] == [200, 200], results
    assert [status_code for status_code, _ in replay_results] == [200, 200], (
        replay_results
    )
    assert replay_results[0][1]["event_id"] == replay_results[1][1]["event_id"]
    assert sorted(status_code for status_code, _ in session_results) == [200, 201]
    assert session_results[0][1]["id"] == session_results[1][1]["id"]
    assert len({payload["path_id"] for _, payload in results}) == 1
    with admin_database.session_factory() as session:
        path = session.scalar(
            select(LearningPath).where(
                LearningPath.user_id == user_id,
                LearningPath.course_id == course_id,
                LearningPath.content_version_id == version_id,
                LearningPath.path_type == "beginner",
            )
        )
        assert path is not None
        assert path.current_knowledge_point_source_id == point_source_ids[1]
        assert path.last_position["client_event_id"] == (
            f"position:{browser_session_id}:3"
        )
        assert session.scalar(
            select(func.count()).select_from(LearningPath).where(
                LearningPath.user_id == user_id,
                LearningPath.course_id == course_id,
            )
        ) == 1
        assert session.scalar(
            select(func.count()).select_from(LearningEvent).where(
                LearningEvent.user_id == user_id,
                LearningEvent.event_type == "learning_position_updated",
            )
        ) == 3
        assert session.scalar(
            select(func.count()).select_from(LearningSession).where(
                LearningSession.user_id == user_id,
                LearningSession.course_id == course_id,
                LearningSession.status == "active",
            )
        ) == 1
    admin_database.engine.dispose()
    runtime_database.engine.dispose()
    second_runtime_database.engine.dispose()
