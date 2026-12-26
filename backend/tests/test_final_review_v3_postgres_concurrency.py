from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.core.security import (
    Principal,
    RoleAssignment,
    digest_access_token,
    require_bearer_authentication,
)
from os_agent_system.main import create_app
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning import api as learning_api
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
    FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
    FinalReviewComposition,
)
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.pilot.models import PilotConsentEvent

POSTGRES_TEST_URL_ENV = "OS_AGENT_POSTGRES_TEST_URL"
TEST_PEPPER = "postgres-final-review-v3-pepper-0123456789abcdef"
CONSENT_DOCUMENT = (
    Path(__file__).resolve().parents[2] / "config/pilot-consent.template.md"
)


def test_concurrent_v3_final_review_assembly_returns_one_attempt_and_one_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin_url = os.environ.get(POSTGRES_TEST_URL_ENV)
    if not admin_url:
        pytest.skip(f"{POSTGRES_TEST_URL_ENV} is not configured")
    suffix = uuid4().hex[:12].upper()
    tokens = tuple(
        f"osa_pg_final_review_{uuid4().hex}{uuid4().hex}" for _ in range(2)
    )
    consent_sha256 = hashlib.sha256(CONSENT_DOCUMENT.read_bytes()).hexdigest()
    admin_database = Database(admin_url)

    with admin_database.session_factory.begin() as session:
        student_role = session.scalar(select(Role).where(Role.code == "student"))
        if student_role is None:
            student_role = Role(code="student", name="学生")
            session.add(student_role)
            session.flush()
        user = User(display_name=f"PostgreSQL V3 final review {suffix}")
        course = Course(code=f"OS-PG-V3-{suffix}", title="V3 总复习并发")
        version = ContentVersion(
            label=f"pg-v3-final-review-{suffix}",
            workbook_sha256=hashlib.sha256(f"workbook:{suffix}".encode()).hexdigest(),
            assets_sha256=hashlib.sha256(f"assets:{suffix}".encode()).hexdigest(),
            source_workbook="/fixture/postgres-final-review.xlsx",
            source_assets="/fixture/postgres-final-review.assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add_all([user, course, version])
        session.flush()
        course.current_content_version_id = version.id
        binding = CoursePathContentBinding(
            course_id=course.id, content_version_id=version.id,
            path_type="course_current", status="active",
        )
        session.add(binding)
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
                *(
                    AccessToken(
                        user_id=user.id,
                        label=f"pg-v3-final-review-{suffix}-{index}",
                        token_digest=digest_access_token(token, TEST_PEPPER),
                        expires_at=datetime.now(UTC) + timedelta(hours=1),
                    )
                    for index, token in enumerate(tokens, start=1)
                ),
            ]
        )
        learning_sessions = [
            LearningSession(
                user_id=user.id,
                course_id=course.id,
                content_version_id=version.id,
                course_path_binding_id=binding.id,
                stage_source_id=FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
            )
            for _ in range(2)
        ]
        session.add_all(learning_sessions)
        session.flush()
        user_id = user.id
        course_id = course.id
        version_id = version.id
        session_ids = [item.id for item in learning_sessions]
    principal = Principal(
        user_id=user_id,
        access_token_id=f"pg-v3-final-review-{suffix}",
        roles=frozenset({"student"}),
        role_assignments=(
            RoleAssignment(
                code="student",
                scope_type="course",
                scope_id=course_id,
            ),
        ),
    )

    def assemble_v3(
        db: object,
        request: object,
        *,
        content_version_id: str,
        random_seed: int,
    ) -> tuple[FinalReviewComposition, dict[str, object]]:
        del db, request
        question_source_ids = (f"Q-PG-V3-{suffix}",)
        composition_digest = hashlib.sha256(
            f"{content_version_id}:{random_seed}".encode()
        ).hexdigest()
        return (
            FinalReviewComposition(
                question_source_ids=question_source_ids,
                type_group_counts={"objective": 1},
                standardized_type_counts={"选择题": 1},
                review_band_counts={"core": 1},
                estimated_minutes=1,
                composition_digest=composition_digest,
            ),
            {
                "algorithm_version": "final-review-v3",
                "blueprint_source_id": FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
                "candidate_pool_identity": {
                    "content_version_id": content_version_id,
                    "blueprint_source_id": FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
                    "candidate_pool_sha256": "a" * 64,
                },
                "chapter_orders": [1],
                "composition_digest": composition_digest,
                "estimated_minutes": 1,
                "question_source_ids": list(question_source_ids),
                "random_seed": random_seed,
                "review_band_counts": {"core": 1},
                "standardized_type_counts": {"选择题": 1},
                "type_group_counts": {"objective": 1},
            },
        )

    monkeypatch.setattr(learning_api, "final_review_v3_enabled", lambda _db, **_: True)
    monkeypatch.setattr(learning_api, "_assemble_final_review_v3_composition", assemble_v3)
    monkeypatch.setattr(
        learning_api,
        "_lock_and_revalidate_learning_authority",
        lambda *_args, **_kwargs: None,
    )
    runtime_databases = [
        Database(admin_url),
        Database(admin_url),
    ]
    settings = Settings(
        environment="test",
        database_url=str(runtime_databases[0].engine.url),
        cors_origins=["http://testserver"],
        model_provider="disabled",
        auth_token_pepper=SecretStr(TEST_PEPPER),
        pilot_consent_document_file=CONSENT_DOCUMENT,
        pilot_consent_policy_sha256=consent_sha256,
        final_review_stage_source_ids=[FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID],
        final_review_anchor_stage_source_ids=[FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID],
    )
    apps = [
        create_app(settings=settings, database=database)
        for database in runtime_databases
    ]
    for app in apps:
        app.dependency_overrides[require_bearer_authentication] = (
            lambda principal=principal: principal
        )
    barrier = Barrier(2)

    try:
        with TestClient(apps[0]) as first_client, TestClient(apps[1]) as second_client:
            clients = (first_client, second_client)
            for index, client in enumerate(clients):
                client.headers["Authorization"] = f"Bearer {tokens[index]}"

            def assemble(index: int) -> tuple[int, dict[str, object]]:
                barrier.wait()
                response = clients[index].post(
                    "/api/v1/stages/assemble",
                    json={
                        "session_id": session_ids[index],
                        "stage_source_id": FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                    },
                )
                return response.status_code, response.json()

            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(assemble, (0, 1)))

        assert sorted(status_code for status_code, _ in results) == [200, 409], results
        created = next(payload for status_code, payload in results if status_code == 200)
        replay = next(payload for status_code, payload in results if status_code == 409)
        detail = cast(dict[str, object], replay["detail"])
        assert detail["code"] == "stage_attempt_in_progress"
        assert detail["stage_attempt_id"] == created["stage_attempt_id"]
        assert detail["composition_digest"] == created["composition_digest"]
        with admin_database.session_factory() as session:
            assert session.scalar(
                select(func.count())
                .select_from(StageAttempt)
                .where(
                    StageAttempt.user_id == user_id,
                    StageAttempt.course_id == course_id,
                    StageAttempt.content_version_id == version_id,
                    StageAttempt.path_type == "final_review",
                    StageAttempt.stage_source_id
                    == FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID,
                )
            ) == 1
            assert session.scalar(
                select(func.count())
                .select_from(LearningSession)
                .where(LearningSession.user_id == user_id)
            ) == 2
    finally:
        admin_database.engine.dispose()
        for database in runtime_databases:
            database.engine.dispose()
