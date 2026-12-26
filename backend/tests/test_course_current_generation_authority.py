from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_content_review_qa_authorization import _configure_signed_ledger

from os_agent_system.core.database import Database
from os_agent_system.core.security import Principal
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    RemediationRoute,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.content.validator import sha256_asset_tree
from os_agent_system.modules.learning.course_current_authority import (
    CourseCurrentGenerationChanged,
    require_session_generation_authority,
    resolve_course_current_authority,
)
from os_agent_system.modules.learning.models import LearningSession


def _version(session: Session, suffix: str, *, published: bool = True) -> ContentVersion:
    version = ContentVersion(
        label=f"authority-{suffix}",
        workbook_sha256=suffix * 64,
        assets_sha256=suffix.upper() * 64,
        source_workbook=f"/fixture/{suffix}.xlsx",
        source_assets=f"/fixture/{suffix}-assets",
        status="published" if published else "staging",
        validation_status="ready",
        teacher_approved=published,
    )
    session.add(version)
    session.flush()
    return version


def _principal(user_id: str) -> Principal:
    return Principal(
        user_id=user_id,
        access_token_id="authority-token",
        roles=frozenset({"student"}),
        role_assignments=(),
    )


def _course_current(
    session: Session,
    *,
    course: Course,
    version: ContentVersion,
    status: str = "active",
) -> CoursePathContentBinding:
    binding = CoursePathContentBinding(
        course_id=course.id,
        path_type="course_current",
        content_version_id=version.id,
        status=status,
    )
    session.add(binding)
    session.flush()
    return binding


@pytest.mark.parametrize("path_type", ["beginner", "final_review"])
def test_resolves_exact_active_public_course_current_binding(
    database: Database, path_type: str
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject=f"authority:public:{path_type}")
        course = Course(code=f"AUTH-PUBLIC-{path_type}", title="Authority")
        session.add_all([user, course])
        session.flush()
        version = _version(session, "a")
        course.current_content_version_id = version.id
        binding = _course_current(session, course=course, version=version)
        user_id, course_id, binding_id, version_id = (
            user.id,
            course.id,
            binding.id,
            version.id,
        )

    with database.session_factory() as session:
        authority = resolve_course_current_authority(
            session, user_id=user_id, course_id=course_id, path_type=path_type
        )

    assert authority is not None
    assert (authority.binding_id, authority.content_version_id) == (
        binding_id,
        version_id,
    )
    assert authority.access_mode == "public"
    assert authority.writable is True


def test_draft_preview_is_exact_and_read_only(database: Database) -> None:
    with database.session_factory.begin() as session:
        previewer = User(external_subject="authority:previewer")
        other = User(external_subject="authority:other")
        course = Course(code="AUTH-PREVIEW", title="Authority")
        role = Role(code="content_previewer", name="预览")
        session.add_all([previewer, other, course, role])
        session.flush()
        version = _version(session, "b", published=False)
        binding = _course_current(session, course=course, version=version, status="draft")
        session.add(
            UserRole(
                user_id=previewer.id,
                role_id=role.id,
                scope_type="content_version",
                scope_id=version.id,
            )
        )
        previewer_id, other_id, course_id, binding_id = (
            previewer.id,
            other.id,
            course.id,
            binding.id,
        )

    with database.session_factory() as session:
        allowed = resolve_course_current_authority(
            session,
            user_id=previewer_id,
            course_id=course_id,
            path_type="beginner",
        )
        denied = resolve_course_current_authority(
            session,
            user_id=other_id,
            course_id=course_id,
            path_type="beginner",
        )

    assert allowed is not None
    assert allowed.binding_id == binding_id
    assert allowed.access_mode == "teacher_review_online"
    assert allowed.writable is False
    assert denied is None


@pytest.mark.parametrize("qa_status, expired", [("revoked", False), ("active", True)])
def test_draft_qa_requires_active_unexpired_exact_authorization(
    database: Database, qa_status: str, expired: bool
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject=f"authority:qa:{qa_status}:{expired}")
        course = Course(code=f"AUTH-QA-{qa_status}-{expired}", title="Authority")
        session.add_all([user, course])
        session.flush()
        version = _version(session, "c", published=False)
        binding = _course_current(session, course=course, version=version, status="draft")
        session.add(
            ContentReviewQaAuthorization(
                user_id=user.id,
                course_id=course.id,
                course_path_binding_id=binding.id,
                content_version_id=version.id,
                intended_delta_sha256="d" * 64,
                expires_at=datetime.now(UTC) + timedelta(days=-1 if expired else 1),
                status=qa_status,
            )
        )
        user_id, course_id = user.id, course.id

    with database.session_factory() as session:
        authority = resolve_course_current_authority(
            session, user_id=user_id, course_id=course_id, path_type="final_review"
        )

    assert authority is None


def test_draft_qa_write_is_exact_and_session_generation_never_revives(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="authority:qa:exact")
        course = Course(code="AUTH-QA-EXACT", title="Authority")
        session.add_all([user, course])
        session.flush()
        version_a = _version(session, "d", published=False)
        version_b = _version(session, "e", published=False)
        first = _course_current(session, course=course, version=version_a, status="draft")
        session.add(
            ContentReviewQaAuthorization(
                user_id=user.id,
                course_id=course.id,
                course_path_binding_id=first.id,
                content_version_id=version_a.id,
                intended_delta_sha256="e" * 64,
                expires_at=datetime.now(UTC) + timedelta(days=1),
                status="active",
            )
        )
        learning_session = LearningSession(
            user_id=user.id,
            course_id=course.id,
            content_version_id=version_a.id,
            course_path_binding_id=first.id,
        )
        session.add(learning_session)
        session.flush()
        user_id, session_id, course_id, version_b_id = (
            user.id,
            learning_session.id,
            course.id,
            version_b.id,
        )
        first.status = "retired"
        second = _course_current(session, course=course, version=version_b, status="draft")
        session.flush()
        second.status = "retired"
        _course_current(session, course=course, version=version_a, status="draft")

    with database.session_factory() as session:
        stale = session.get(LearningSession, session_id)
        assert stale is not None
        with pytest.raises(CourseCurrentGenerationChanged):
            require_session_generation_authority(
                session,
                learning_session=stale,
                principal=_principal(user_id),
                path_type="beginner",
            )
        assert resolve_course_current_authority(
            session,
            user_id=user_id,
            course_id=course_id,
            path_type="beginner",
        ) is None
        assert version_b_id != stale.content_version_id


def test_session_requires_exact_current_binding_and_version(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="authority:session:mismatch")
        course = Course(code="AUTH-SESSION-MISMATCH", title="Authority")
        session.add_all([user, course])
        session.flush()
        version = _version(session, "f")
        other_version = _version(session, "g")
        course.current_content_version_id = version.id
        binding = _course_current(session, course=course, version=version)
        retired_binding = _course_current(
            session, course=course, version=other_version, status="retired"
        )
        sessions = [
            LearningSession(
                user_id=user.id,
                course_id=course.id,
                content_version_id=version.id,
                course_path_binding_id=None,
            ),
            LearningSession(
                user_id=user.id,
                course_id=course.id,
                content_version_id=version.id,
                course_path_binding_id=retired_binding.id,
            ),
            LearningSession(
                user_id=user.id,
                course_id=course.id,
                content_version_id=other_version.id,
                course_path_binding_id=binding.id,
            ),
        ]
        session.add_all(sessions)
        session.flush()
        user_id, session_ids = user.id, [item.id for item in sessions]

    with database.session_factory() as session:
        for session_id in session_ids:
            stored = session.get(LearningSession, session_id)
            assert stored is not None
            with pytest.raises(CourseCurrentGenerationChanged):
                require_session_generation_authority(
                    session,
                    learning_session=stored,
                    principal=_principal(user_id),
                    path_type="final_review",
                )


def _authorize_seeded_review_qa(
    database: Database,
    seeded_ids: dict[str, str],
) -> str:
    with database.session_factory.begin() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        active = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert user_id is not None and version is not None and active is not None
        active.status = "retired"
        version.status, version.teacher_approved = "staging", False
        course = session.get(Course, active.course_id)
        assert course is not None
        draft = _course_current(
            session,
            course=course,
            version=version,
            status="draft",
        )
        session.add(
            ContentReviewQaAuthorization(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                course_path_binding_id=draft.id,
                content_version_id=version.id,
                intended_delta_sha256="f" * 64,
                expires_at=datetime.now(UTC) + timedelta(days=1),
                status="active",
            )
        )
        stage = session.scalar(
            select(LearningStage).where(LearningStage.source_id == "STG-01-1")
        )
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001")
        )
        assert stage is not None and point is not None
        session.add(
            RemediationRoute(
                content_version_id=version.id,
                source_id="REM-QA-01",
                knowledge_point_id=point.id,
                stage_id=stage.id,
                trigger_condition="阶段未通过",
                weakness_description="QA 补弱",
                steps="重新阅读知识点。",
                completion_standard="完成补弱。",
                retest_strategy="重新作答。",
                rule_status="approved",
            )
        )
        return draft.id


def test_exact_review_qa_can_complete_session_workflow_and_revocation_blocks_next_write(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding_id = _authorize_seeded_review_qa(database, seeded_ids)
    with database.session_factory.begin() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        assert user_id is not None
        digest = _configure_signed_ledger(
            tmp_path,
            monkeypatch,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            binding_id=binding_id,
            version_id=seeded_ids["content_version_id"],
            allowed_tables={
                "learning_sessions": 1,
                "learning_paths": 4,
                "learning_events": 16,
                "stage_attempts": 4,
                "question_attempts": 4,
                "mastery_states": 16,
                "wrong_book_entries": 8,
                "review_schedules": 16,
            },
            allowed_event_types=[
                "session_started",
                "stage_assembled",
                "question_attempt_recorded",
                "stage_evaluated",
                "remediation_completed",
                "position_updated",
            ],
        )
        authorization = session.scalar(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.course_path_binding_id == binding_id
            )
        )
        assert authorization is not None
        authorization.intended_delta_sha256 = digest
    created = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert created.status_code == 201
    assert created.json()["course_path_binding_id"] == binding_id
    positioned = client.put(
        "/api/v1/learning/position",
        json={
            **seeded_ids,
            "course_path_binding_id": binding_id,
            "path_type": "beginner",
            "stage_source_id": "STG-01-1",
            "knowledge_point_source_id": "KP-01-001",
            "client_event_id": "review-qa:position",
        },
    )
    assert positioned.status_code == 200
    assembled = client.post(
        "/api/v1/stages/assemble",
        json={"session_id": created.json()["id"], "stage_source_id": "STG-01-1"},
    )
    assert assembled.status_code == 200
    question_source_id = assembled.json()["question_source_ids"][0]
    assets_root = tmp_path / "review-qa-assets"
    figure = assets_root / "figures" / "review-qa.png"
    figure.parent.mkdir(parents=True)
    figure.write_bytes(b"\x89PNG\r\n\x1a\nreview-qa")
    client.app.state.settings.content_assets = assets_root
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.assets_sha256 = sha256_asset_tree(assets_root)[0]
        session.add(
            ContentAsset(
                content_version_id=version.id,
                source_id="AST-REVIEW-QA",
                asset_scope="question",
                question_source_id=question_source_id,
                asset_type="image",
                primary_relative_path="figures/review-qa.png",
                hash_manifest=hashlib.sha256(figure.read_bytes()).hexdigest(),
                review_status="approved",
            )
        )
    detail = client.get(
        f"/api/v1/learning/sessions/{created.json()['id']}/stage-attempts/"
        f"{assembled.json()['stage_attempt_id']}"
    )
    assert detail.status_code == 200
    assert detail.json()["content_version_is_current"] is True
    assert detail.json()["questions"][0]["assets"] == [
        {"source_id": "AST-REVIEW-QA", "asset_type": "image", "variants": ["primary"]}
    ]
    asset = client.get(
        f"/api/v1/learning/sessions/{created.json()['id']}/stage-attempts/"
        f"{assembled.json()['stage_attempt_id']}/questions/{question_source_id}/"
        "assets/AST-REVIEW-QA/primary"
    )
    assert asset.status_code == 200
    assert asset.content == figure.read_bytes()
    attempted = client.post(
        f"/api/v1/learning/sessions/{created.json()['id']}/attempts",
        json={
            "client_event_id": "review-qa:attempt",
            "stage_attempt_id": assembled.json()["stage_attempt_id"],
            "question_source_id": assembled.json()["question_source_ids"][0],
            "response": "错误答案",
        },
    )
    assert attempted.status_code == 201
    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": created.json()["id"],
            "stage_attempt_id": assembled.json()["stage_attempt_id"],
        },
    )
    assert evaluated.status_code == 200
    remediation = client.get(
        f"/api/v1/learning/sessions/{created.json()['id']}/remediation/"
        f"{assembled.json()['stage_attempt_id']}"
    )
    assert remediation.status_code == 200
    completed = client.post(
        f"/api/v1/learning/sessions/{created.json()['id']}/remediation/"
        f"{assembled.json()['stage_attempt_id']}/complete",
        json={"client_event_id": "review-qa:remediation"},
    )
    assert completed.status_code == 200
    with database.session_factory() as session:
        authorization = session.scalar(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.course_path_binding_id == binding_id
            )
        )
        assert authorization is not None
        counters_before_excess = dict(authorization.usage_counters)
    excess = client.post(
        "/api/v1/learning/sessions",
        json=seeded_ids,
    )
    assert excess.status_code == 409
    assert excess.json()["detail"]["code"] == "review_qa_delta_limit_reached"
    with database.session_factory() as session:
        authorization = session.scalar(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.course_path_binding_id == binding_id
            )
        )
        assert authorization is not None
        assert authorization.usage_counters == counters_before_excess
    with database.session_factory.begin() as session:
        authorization = session.scalar(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.course_path_binding_id == binding_id
            )
        )
        assert authorization is not None
        authorization.status = "revoked"
    blocked = client.put(
        "/api/v1/learning/position",
        json={
            **seeded_ids,
            "path_type": "beginner",
            "stage_source_id": "STG-01-1",
            "knowledge_point_source_id": "KP-01-001",
            "client_event_id": "review-qa:revoked-write",
        },
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "content_generation_changed"


def test_overview_exposes_review_qa_and_hides_draft_from_ordinary_student(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    binding_id = _authorize_seeded_review_qa(database, seeded_ids)

    qa_overview = client.get("/api/v1/learning/overview")
    assert qa_overview.status_code == 200
    course = next(
        item for item in qa_overview.json() if item["course_id"] == seeded_ids["course_id"]
    )
    assert course["learning_access_mode"] == "review_qa"
    assert course["access_mode"] == "preview"
    assert course["stages"]

    with database.session_factory.begin() as session:
        authorization = session.scalar(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.course_path_binding_id == binding_id
            )
        )
        assert authorization is not None
        authorization.status = "revoked"

    ordinary_overview = client.get("/api/v1/learning/overview")
    assert ordinary_overview.status_code == 200
    ordinary_course = next(
        item
        for item in ordinary_overview.json()
        if item["course_id"] == seeded_ids["course_id"]
    )
    assert ordinary_course == {
        "next_action": None,
        "course_id": seeded_ids["course_id"],
        "course_code": "OS-TEST",
        "course_title": "操作系统",
        "content_version_id": "",
        "content_version_label": "",
        "teacher_review_status": None,
        "exam_408_teacher_review_status": None,
        "access_mode": "preview",
        "learning_access_mode": "content_under_review",
        "available_paths": [],
        "selected_learning_goal": "beginner",
        "continue_target": None,
        "chapters": [],
        "stages": [],
    }
    direct = client.get(
        "/api/v1/learning/knowledge-points/KP-01-001",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert direct.status_code == 409
    assert direct.json()["detail"]["code"] == "content_under_review"
