from __future__ import annotations

import hashlib
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Base, Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.main import create_app
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.content.models import (
    ContentStagingRow,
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
from os_agent_system.modules.pilot.models import PilotConsentEvent

FIXTURE_TOKEN = "osa_fixture_0123456789abcdef0123456789abcdef"
FIXTURE_PEPPER = "fixture-pepper-0123456789abcdef0123456789abcdef"
FIXTURE_CONSENT_DOCUMENT = "# 测试知情同意\n\n仅供自动化测试。\n"
FIXTURE_CONSENT_POLICY_SHA256 = hashlib.sha256(
    FIXTURE_CONSENT_DOCUMENT.encode("utf-8")
).hexdigest()


@pytest.fixture
def database(tmp_path: Path) -> Generator[Database, None, None]:
    test_database = Database(f"sqlite+pysqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(test_database.engine)
    yield test_database
    test_database.engine.dispose()


@pytest.fixture
def sqlite_engine() -> Generator[Engine, None, None]:
    engine = create_engine("sqlite://")
    yield engine
    engine.dispose()


@pytest.fixture
def seeded_ids(database: Database) -> dict[str, str]:
    with database.session_factory.begin() as session:
        user = User(display_name="测试学生")
        course = Course(code="OS-TEST", title="操作系统")
        content_version = ContentVersion(
            label="test-v1",
            workbook_sha256="a" * 64,
            assets_sha256="b" * 64,
            source_workbook="/fixture/content.xlsx",
            source_assets="/fixture/assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([user, course, content_version])
        session.flush()
        course.current_content_version_id = content_version.id
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=content_version.id,
                status="active",
            )
        )
        student_role = Role(code="student", name="学生")
        session.add(student_role)
        session.flush()
        session.add(
            UserRole(
                user_id=user.id,
                role_id=student_role.id,
                scope_type="course",
                scope_id=course.id,
            )
        )
        session.add(Enrollment(user_id=user.id, course_id=course.id))
        session.add(
            PilotConsentEvent(
                user_id=user.id,
                consent_version="pilot-consent-v1",
                policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
                decision="granted",
                adult_confirmed=True,
            )
        )
        session.add(
            AccessToken(
                user_id=user.id,
                label="pytest",
                token_digest=digest_access_token(FIXTURE_TOKEN, FIXTURE_PEPPER),
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        points = [
            KnowledgePoint(
                content_version_id=content_version.id,
                source_id=source_id,
                chapter_order=1,
                chapter="进程管理",
                learning_unit="进程基础",
                node_type="knowledge_point",
                name=source_id,
                review_status="approved",
            )
            for source_id in ("KP-01-001", "KP-01-002", "KP-99-001")
        ]
        questions = [
            Question(
                content_version_id=content_version.id,
                source_id=source_id,
                source_type="fixture",
                chapter="进程管理",
                question_type="single_choice",
                prompt=source_id,
                standard_answer={
                    "Q-0001": "A",
                    "Q-0002": "C",
                    "Q-9999": "B",
                }[source_id],
                review_status="approved",
            )
            for source_id in ("Q-0001", "Q-0002", "Q-9999")
        ]
        session.add_all([*points, *questions])
        session.flush()
        session.add_all(
            [
                QuestionKnowledgePoint(
                    question_id=question.id,
                    knowledge_point_id=point.id,
                    is_primary=True,
                    weight=1.0,
                )
                for question, point in zip(questions, points, strict=True)
            ]
        )
        session.add_all(
            [
                QuestionGovernance(
                    content_version_id=content_version.id,
                    question_id=question.id,
                    standardized_type="single_choice",
                    auto_score_eligibility="eligible",
                    source_governance_status="approved",
                    default_pool_eligible=True,
                )
                for question in questions
            ]
        )
        stage = LearningStage(
            content_version_id=content_version.id,
            source_id="STG-01-1",
            stage_order=1,
            chapter_order=1,
            chapter="进程管理",
            difficulty_level="基础",
            objective="掌握进程管理基础",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add(stage)
        session.flush()
        stage_links = [
            LearningStageKnowledgePoint(
                content_version_id=content_version.id,
                stage_id=stage.id,
                knowledge_point_id=points[0].id,
                position=1,
            ),
            LearningStageKnowledgePoint(
                content_version_id=content_version.id,
                stage_id=stage.id,
                knowledge_point_id=points[1].id,
                position=2,
            ),
        ]
        session.add_all(
            [
                ContentStagingRow(
                    content_version_id=content_version.id,
                    sheet_name="学习阶段",
                    row_number=2,
                    source_key="STG-01-1",
                    payload={
                        "阶段ID": "STG-01-1",
                        "知识点ID清单": "KP-01-001\uFF1BKP-01-002",
                    },
                ),
                *stage_links,
                StageBlueprint(
                    content_version_id=content_version.id,
                    source_id="TB-01-1",
                    stage_id=stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=2,
                    available_question_count=2,
                    parameter_status="approved",
                ),
            ]
        )
        return {
            "course_id": course.id,
            "content_version_id": content_version.id,
        }


@pytest.fixture
def normal_privacy_consent(database: Database, seeded_ids: dict[str, str]) -> None:
    with database.session_factory.begin() as session:
        users = select(Enrollment.user_id).where(Enrollment.course_id == seeded_ids["course_id"])
        events = session.scalars(
            select(PilotConsentEvent).where(PilotConsentEvent.user_id.in_(users))
        )
        for consent in events:
            consent.adult_confirmed = False


@pytest.fixture
def client(database: Database) -> Generator[TestClient, None, None]:
    consent_document = Path(database.engine.url.database or "").parent / "pilot-consent.md"
    consent_document.write_text(FIXTURE_CONSENT_DOCUMENT, encoding="utf-8")
    settings = Settings(
        environment="test",
        database_url=str(database.engine.url),
        cors_origins=["http://testserver"],
        model_provider="disabled",
        auth_token_pepper=SecretStr(FIXTURE_PEPPER),
        pilot_consent_document_file=consent_document,
        pilot_consent_policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        beginner_stage_source_ids=["STG-01-1", "STG-01-2"],
        final_review_stage_source_ids=["STG-01-1", "STG-01-2"],
        final_review_anchor_stage_source_ids=["STG-01-1", "STG-01-2"],
    )
    with TestClient(create_app(settings=settings, database=database)) as test_client:
        test_client.headers["Authorization"] = f"Bearer {FIXTURE_TOKEN}"
        yield test_client
