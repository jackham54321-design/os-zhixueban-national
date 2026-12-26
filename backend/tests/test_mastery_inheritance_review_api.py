from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    Question,
    QuestionGovernance,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.content.publisher import rollback_content_version
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning import api as learning_api
from os_agent_system.modules.learning.inheritance import (
    derive_mastery_for_target_version,
    register_knowledge_point_version_mapping,
)
from os_agent_system.modules.learning.inheritance_rechecks import (
    count_ready_student_rechecks_by_course,
)
from os_agent_system.modules.learning.inheritance_reviews import (
    count_ready_content_revision_handoffs_by_course,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceRecheckAssignment,
    MasteryInheritanceRecheckAssignmentRun,
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
    MasteryState,
)
from os_agent_system.modules.pilot.models import PilotConsentEvent


def _teacher_headers(
    client: TestClient,
    database: Database,
    *,
    course_id: str,
    label: str,
) -> dict[str, str]:
    token = f"osa_teacher_inheritance_{label}_0123456789abcdef"
    pepper = client.app.state.settings.resolved_auth_token_pepper
    assert pepper
    with database.session_factory.begin() as session:
        teacher = User(display_name=f"复核教师-{label}")
        role = session.scalar(select(Role).where(Role.code == "teacher"))
        if role is None:
            role = Role(code="teacher", name="教师")
            session.add(role)
        session.add(teacher)
        session.flush()
        session.add(
            UserRole(
                user_id=teacher.id,
                role_id=role.id,
                scope_type="course",
                scope_id=course_id,
            )
        )
        session.add(
            AccessToken(
                user_id=teacher.id,
                label=f"pytest-inheritance-{label}",
                token_digest=digest_access_token(token, pepper),
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
    return {"Authorization": f"Bearer {token}"}


def _create_review_required_difference(
    database: Database,
    seeded_ids: dict[str, str],
) -> str:
    with database.session_factory.begin() as session:
        student_id = session.scalar(
            select(AccessToken.user_id).where(AccessToken.label == "pytest")
        )
        assert student_id is not None
        target_points = list(
            session.scalars(
                select(KnowledgePoint).where(
                    KnowledgePoint.content_version_id == seeded_ids["content_version_id"]
                )
            )
        )
        target = next(point for point in target_points if point.source_id == "KP-01-001")
        for point in target_points:
            if point.id != target.id:
                point.review_status = "excluded"
        source = ContentVersion(
            label="test-v0",
            workbook_sha256="9" * 64,
            assets_sha256="8" * 64,
            source_workbook="/fixture/test-v0.xlsx",
            source_assets="/fixture/test-v0-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(source)
        session.flush()
        session.add(
            KnowledgePoint(
                content_version_id=source.id,
                source_id="KP-01-001",
                chapter="进程管理",
                node_type="knowledge_point",
                name="旧进程知识点",
                review_status="approved",
            )
        )
        session.add(
            MasteryState(
                user_id=student_id,
                course_id=seeded_ids["course_id"],
                content_version_id=source.id,
                knowledge_point_source_id="KP-01-001",
                mastery=0.75,
                evidence_count=2,
            )
        )
        session.flush()
        register_knowledge_point_version_mapping(
            session,
            source_content_version_id=source.id,
            target_content_version_id=seeded_ids["content_version_id"],
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-01-001",
            decision="substantive_change",
            rule_version="mapping-v1",
        )
        derived = derive_mastery_for_target_version(
            session,
            user_id=student_id,
            course_id=seeded_ids["course_id"],
            source_content_version_id=source.id,
            target_content_version_id=seeded_ids["content_version_id"],
            rule_version="mastery-inheritance-v1",
        )
        assert derived.review_required_target_source_ids == ("KP-01-001",)
        return student_id


def _assign_student_recheck(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    *,
    label: str,
) -> tuple[dict[str, str], dict[str, object], dict[str, object]]:
    _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label=label,
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    assert (
        client.post(
            f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
            "/acknowledge",
            json={"course_id": seeded_ids["course_id"]},
            headers=headers,
        ).status_code
        == 201
    )
    disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": f"{label}-plan",
            "action": "student_recheck",
        },
        headers=headers,
    )
    assert disposition.status_code == 201
    assigned = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/student-recheck-assignments",
        json={
            "course_id": seeded_ids["course_id"],
            "disposition_id": disposition.json()["id"],
            "client_event_id": f"{label}-assignment",
            "due_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        },
        headers=headers,
    )
    assert assigned.status_code == 201
    return headers, pending, disposition.json()


def test_teacher_can_acknowledge_only_own_course_aggregate_difference(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    student_id = _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="allowed",
    )

    student_denied = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert student_denied.status_code == 403
    listed = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )

    assert listed.status_code == 200
    assert len(listed.json()) == 1
    item = listed.json()[0]
    assert item["source_content_version_label"] == "test-v0"
    assert item["target_content_version_label"] == "test-v1"
    assert item["source_knowledge_point_source_id"] == "KP-01-001"
    assert item["target_knowledge_point_source_id"] == "KP-01-001"
    assert item["target_knowledge_point_name"] == "KP-01-001"
    assert item["reason_code"] == "mapping_requires_review"
    assert item["affected_learner_count"] == 1
    assert student_id not in json.dumps(item)

    acknowledged = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{item['review_key']}/acknowledge",
        json={
            "course_id": seeded_ids["course_id"],
            "note": "定义有变化，保留原始证据并安排后续复核。",
        },
        headers=headers,
    )

    assert acknowledged.status_code == 201
    assert acknowledged.json()["status"] == "acknowledged"
    assert acknowledged.json()["review_key"] == item["review_key"]
    replayed = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{item['review_key']}/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert replayed.status_code == 200
    assert replayed.json() == acknowledged.json()
    assert (
        client.get(
            "/api/v1/teacher/mastery-inheritance-reviews",
            params={"course_id": seeded_ids["course_id"]},
            headers=headers,
        ).json()
        == []
    )
    with database.session_factory() as session:
        review = session.scalar(select(MasteryInheritanceReview))
        target_mastery = session.scalar(
            select(MasteryState).where(
                MasteryState.user_id == student_id,
                MasteryState.content_version_id == seeded_ids["content_version_id"],
            )
        )
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action == "learning.mastery_inheritance.review_acknowledged"
            )
        )
        assert review is not None
        assert review.note == "定义有变化，保留原始证据并安排后续复核。"
        assert target_mastery is None
        assert audit is not None
        assert student_id not in json.dumps(audit.details)


def test_teacher_recheck_write_routes_lock_identity_then_course_before_rows(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="lock-order",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    steps: list[str] = []
    original_identity = learning_api.IdentityDatabaseApi.lock_and_validate_token_subject
    original_course = learning_api.acquire_learning_path_authority_lock
    original_acknowledge = learning_api.acknowledge_mastery_inheritance_review
    original_disposition = learning_api.append_mastery_inheritance_review_disposition
    original_assignment = learning_api.create_mastery_inheritance_recheck_assignment_run

    def record_identity(
        identity_api: object,
        *,
        access_token_id: str,
        user_id: str,
    ) -> bool:
        steps.append("identity")
        return original_identity(
            identity_api,
            access_token_id=access_token_id,
            user_id=user_id,
        )

    def record_course(*args: object, **kwargs: object) -> None:
        steps.append("course_current")
        original_course(*args, **kwargs)

    def record_acknowledge(*args: object, **kwargs: object) -> object:
        steps.append("rows")
        return original_acknowledge(*args, **kwargs)

    def record_disposition(*args: object, **kwargs: object) -> object:
        steps.append("rows")
        return original_disposition(*args, **kwargs)

    def record_assignment(*args: object, **kwargs: object) -> object:
        steps.append("rows")
        return original_assignment(*args, **kwargs)

    monkeypatch.setattr(
        learning_api.IdentityDatabaseApi,
        "lock_and_validate_token_subject",
        record_identity,
    )
    monkeypatch.setattr(
        learning_api,
        "acquire_learning_path_authority_lock",
        record_course,
    )
    monkeypatch.setattr(
        learning_api,
        "acknowledge_mastery_inheritance_review",
        record_acknowledge,
    )
    monkeypatch.setattr(
        learning_api,
        "append_mastery_inheritance_review_disposition",
        record_disposition,
    )
    monkeypatch.setattr(
        learning_api,
        "create_mastery_inheritance_recheck_assignment_run",
        record_assignment,
    )

    acknowledged = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert acknowledged.status_code == 201
    assert steps == ["identity", "course_current", "rows"]

    steps.clear()
    disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "lock-order-disposition",
            "action": "student_recheck",
        },
        headers=headers,
    )
    assert disposition.status_code == 201
    assert steps == ["identity", "course_current", "rows"]

    steps.clear()
    assigned = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/student-recheck-assignments",
        json={
            "course_id": seeded_ids["course_id"],
            "disposition_id": disposition.json()["id"],
            "client_event_id": "lock-order-assignment",
            "due_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        },
        headers=headers,
    )
    assert assigned.status_code == 201
    assert steps == ["identity", "course_current", "rows"]


def test_teacher_cannot_acknowledge_another_course_or_unknown_difference(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _create_review_required_difference(database, seeded_ids)
    other_headers = _teacher_headers(
        client,
        database,
        course_id="not-the-review-course",
        label="other",
    )

    denied = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=other_headers,
    )
    assert denied.status_code == 403
    with database.session_factory() as session:
        assert session.scalar(select(MasteryInheritanceReview)) is None


def test_teacher_can_append_an_immutable_course_scoped_disposition_after_acknowledgement(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    student_id = _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="disposition",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    acknowledged = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert acknowledged.status_code == 201

    initial = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "disposition-initial",
            "action": "student_recheck",
            "note": "先准备新版的局部复核，不改写旧学习事实。",
        },
        headers=headers,
    )

    assert initial.status_code == 201
    initial_body = initial.json()
    assert initial_body["action"] == "student_recheck"
    assert initial_body["supersedes_disposition_id"] is None
    replayed = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "disposition-initial",
            "action": "student_recheck",
            "note": "先准备新版的局部复核，不改写旧学习事实。",
        },
        headers=headers,
    )
    assert replayed.status_code == 200
    assert replayed.json() == initial_body
    corrected = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "disposition-correction",
            "action": "content_revision",
            "supersedes_disposition_id": initial_body["id"],
        },
        headers=headers,
    )
    assert corrected.status_code == 201
    assert corrected.json()["supersedes_disposition_id"] == initial_body["id"]
    current = client.get(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}/dispositions",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert current.status_code == 200
    assert current.json()["action"] == "content_revision"
    with database.session_factory() as session:
        assert session.scalar(
            select(MasteryState).where(
                MasteryState.user_id == student_id,
                MasteryState.content_version_id == seeded_ids["content_version_id"],
            )
        ) is None
        disposition_audits = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.action
                    == "learning.mastery_inheritance.disposition_recorded"
                )
            )
        )
        assert len(disposition_audits) == 2
        assert student_id not in json.dumps([audit.details for audit in disposition_audits])


def test_teacher_can_read_current_content_revision_handoff_without_writing(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="content-revision-handoff",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    assert (
        client.post(
            f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
            "/acknowledge",
            json={"course_id": seeded_ids["course_id"]},
            headers=headers,
        ).status_code
        == 201
    )
    planned = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "content-revision-handoff-plan",
            "action": "content_revision",
            "note": "修订定义，保留旧版本证据。",
        },
        headers=headers,
    )
    assert planned.status_code == 201
    with database.session_factory() as session:
        counts_before = (
            len(list(session.scalars(select(ContentVersion)))),
            len(list(session.scalars(select(MasteryInheritanceReview)))),
            len(list(session.scalars(select(AuditEvent)))),
        )

    handoffs = client.get(
        "/api/v1/teacher/mastery-inheritance-content-revision-handoffs",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )

    assert handoffs.status_code == 200
    assert handoffs.json() == [
        {
            "review_key": pending["review_key"],
            "course_id": seeded_ids["course_id"],
            "source_content_version_id": pending["source_content_version_id"],
            "source_content_version_label": "test-v0",
            "revision_base_content_version_id": pending[
                "target_content_version_id"
            ],
            "revision_base_content_version_label": "test-v1",
            "source_knowledge_point_source_id": "KP-01-001",
            "target_knowledge_point_source_id": "KP-01-001",
            "target_knowledge_point_name": "KP-01-001",
            "reason_code": "mapping_requires_review",
            "rule_version": "mastery-inheritance-v1",
            "note": "修订定义，保留旧版本证据。",
            "decided_at": planned.json()["decided_at"],
            "status": "ready_for_source_package",
        }
    ]
    with database.session_factory() as session:
        counts_after = (
            len(list(session.scalars(select(ContentVersion)))),
            len(list(session.scalars(select(MasteryInheritanceReview)))),
            len(list(session.scalars(select(AuditEvent)))),
        )
    assert counts_after == counts_before


def test_content_revision_handoff_stales_and_disappears_when_superseded(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="content-revision-handoff-current-only",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    assert (
        client.post(
            f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
            "/acknowledge",
            json={"course_id": seeded_ids["course_id"]},
            headers=headers,
        ).status_code
        == 201
    )
    planned = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "content-revision-handoff-current-plan",
            "action": "content_revision",
        },
        headers=headers,
    )
    assert planned.status_code == 201
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        source = session.scalar(
            select(ContentVersion).where(ContentVersion.label == "test-v0")
        )
        assert course is not None
        assert source is not None
        course.current_content_version_id = source.id

    stale = client.get(
        "/api/v1/teacher/mastery-inheritance-content-revision-handoffs",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert stale.status_code == 200
    assert stale.json() == []
    other_course_headers = _teacher_headers(
        client,
        database,
        course_id="other-course",
        label="content-revision-handoff-other-course",
    )
    denied = client.get(
        "/api/v1/teacher/mastery-inheritance-content-revision-handoffs",
        params={"course_id": seeded_ids["course_id"]},
        headers=other_course_headers,
    )
    assert denied.status_code == 403
    superseded = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "content-revision-handoff-superseded",
            "action": "none",
            "supersedes_disposition_id": planned.json()["id"],
        },
        headers=headers,
    )
    assert superseded.status_code == 409
    current = client.get(
        "/api/v1/teacher/mastery-inheritance-content-revision-handoffs",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert current.status_code == 200
    assert current.json() == []


def test_teacher_unknown_difference_fails_closed_without_creating_a_review(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="known-course",
    )

    unknown = client.post(
        "/api/v1/teacher/mastery-inheritance-reviews/not-a-real-review/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )

    assert unknown.status_code == 404
    assert unknown.json()["detail"]["code"] == "mastery_inheritance_review_not_found"
    with database.session_factory() as session:
        assert session.scalar(select(MasteryInheritanceReview)) is None


def test_teacher_can_create_one_course_scoped_student_recheck_assignment_batch(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    student_id = _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="student-recheck",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    acknowledged = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert acknowledged.status_code == 201
    disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "student-recheck-plan",
            "action": "student_recheck",
        },
        headers=headers,
    )
    assert disposition.status_code == 201
    ready_to_assign = client.get(
        "/api/v1/teacher/mastery-inheritance-rechecks",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert ready_to_assign.status_code == 200
    assert ready_to_assign.json() == [
        {
            "review_key": pending["review_key"],
            "disposition_id": disposition.json()["id"],
            "source_content_version_label": "test-v0",
            "target_content_version_label": "test-v1",
            "target_knowledge_point_name": "KP-01-001",
            "reason_code": "mapping_requires_review",
            "eligible_learner_count": 1,
            "assigned_learner_count": 0,
            "completed_learner_count": 0,
            "cancelled_learner_count": 0,
            "due_at": None,
            "status": "ready_to_assign",
        }
    ]

    assigned = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/student-recheck-assignments",
        json={
            "course_id": seeded_ids["course_id"],
            "disposition_id": disposition.json()["id"],
            "client_event_id": "student-recheck-assignment",
            "due_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        },
        headers=headers,
    )

    assert assigned.status_code == 201
    assert assigned.json()["status"] == "assigned"
    assert assigned.json()["assigned_learner_count"] == 1
    assigned_plans = client.get(
        "/api/v1/teacher/mastery-inheritance-rechecks",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert assigned_plans.status_code == 200
    assert assigned_plans.json()[0]["status"] == "assigned"
    assert assigned_plans.json()[0]["due_at"] == assigned.json()["due_at"]
    assert assigned_plans.json()[0]["completed_learner_count"] == 0
    assert assigned_plans.json()[0]["cancelled_learner_count"] == 0
    student_tasks = client.get(
        "/api/v1/learning/recheck-assignments",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert student_tasks.status_code == 200
    assert student_tasks.json() == [
        {
            "course_id": seeded_ids["course_id"],
            "course_title": "操作系统",
            "content_version_label": "test-v1",
            "due_at": assigned.json()["due_at"],
            "knowledge_point_name": "KP-01-001",
            "status": "assigned",
            "target_url": (
                "/learn/points/KP-01-001?"
                f"courseId={seeded_ids['course_id']}&stageId=STG-01-1"
            ),
            "cancellation_reason_code": None,
        }
    ]
    replayed = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/student-recheck-assignments",
        json={
            "course_id": seeded_ids["course_id"],
            "disposition_id": disposition.json()["id"],
            "client_event_id": "student-recheck-assignment",
            "due_at": assigned.json()["due_at"],
        },
        headers=headers,
    )
    assert replayed.status_code == 200
    assert replayed.json() == assigned.json()
    with database.session_factory() as session:
        assignment_runs = list(
            session.scalars(select(MasteryInheritanceRecheckAssignmentRun))
        )
        assignments = list(
            session.scalars(select(MasteryInheritanceRecheckAssignment))
        )
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.action
                == "learning.mastery_inheritance.student_recheck_assigned"
            )
        )
        target_mastery = session.scalar(
            select(MasteryState).where(
                MasteryState.user_id == student_id,
                MasteryState.content_version_id == seeded_ids["content_version_id"],
            )
        )
        assert len(assignment_runs) == 1
        assert len(assignments) == 1
        current_binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert current_binding_id is not None
        assert assignment_runs[0].course_path_binding_id == current_binding_id
        assert assignments[0].course_path_binding_id == current_binding_id
        assert assignments[0].user_id == student_id
        assert target_mastery is None
        assert audit is not None
        assert student_id not in json.dumps(audit.details)


def test_student_recheck_assignment_is_not_visible_to_another_student(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _create_review_required_difference(database, seeded_ids)
    teacher_headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="student-recheck-isolation",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=teacher_headers,
    ).json()[0]
    assert (
        client.post(
            f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
            "/acknowledge",
            json={"course_id": seeded_ids["course_id"]},
            headers=teacher_headers,
        ).status_code
        == 201
    )
    disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "student-recheck-isolation-plan",
            "action": "student_recheck",
        },
        headers=teacher_headers,
    )
    assert disposition.status_code == 201
    assert (
        client.post(
            f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
            "/student-recheck-assignments",
            json={
                "course_id": seeded_ids["course_id"],
                "disposition_id": disposition.json()["id"],
                "client_event_id": "student-recheck-isolation-assignment",
                "due_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
            },
            headers=teacher_headers,
        ).status_code
        == 201
    )
    other_token = "osa_other_student_0123456789abcdef"
    pepper = client.app.state.settings.resolved_auth_token_pepper
    assert pepper
    with database.session_factory.begin() as session:
        student_role = session.scalar(select(Role).where(Role.code == "student"))
        assert student_role is not None
        other_student = User(display_name="另一位学生")
        session.add(other_student)
        session.flush()
        session.add_all(
            [
                UserRole(
                    user_id=other_student.id,
                    role_id=student_role.id,
                    scope_type="course",
                    scope_id=seeded_ids["course_id"],
                ),
                AccessToken(
                    user_id=other_student.id,
                    label="pytest-other-student",
                    token_digest=digest_access_token(other_token, pepper),
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                ),
            ]
        )
        session.add(Enrollment(user_id=other_student.id, course_id=seeded_ids["course_id"]))
        session.add(
            PilotConsentEvent(
                user_id=other_student.id,
                consent_version=client.app.state.settings.pilot_consent_version,
                policy_sha256=client.app.state.settings.pilot_consent_policy_sha256,
                decision="granted",
                adult_confirmed=True,
            )
        )

    hidden = client.get(
        "/api/v1/learning/recheck-assignments",
        params={"course_id": seeded_ids["course_id"]},
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert hidden.status_code == 200
    assert hidden.json() == []


def test_cross_course_assigned_rechecks_are_visible_without_course_id(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers, _pending, _disposition = _assign_student_recheck(
        client,
        database,
        seeded_ids,
        label="home-recheck-inbox",
    )
    teacher_denied = client.get(
        "/api/v1/learning/recheck-assignments",
        headers=headers,
    )
    response = client.get("/api/v1/learning/recheck-assignments")

    assert teacher_denied.status_code == 403
    assert response.status_code == 200
    assert [
        {
            "course_id": item["course_id"],
            "course_title": item["course_title"],
            "status": item["status"],
            "knowledge_point_name": item["knowledge_point_name"],
        }
        for item in response.json()
    ] == [
        {
            "course_id": seeded_ids["course_id"],
            "course_title": "操作系统",
            "status": "assigned",
            "knowledge_point_name": "KP-01-001",
        }
    ]
    assert response.json()[0]["target_url"] == (
        "/learn/points/KP-01-001?"
        f"courseId={seeded_ids['course_id']}&stageId=STG-01-1"
    )


def test_authoritative_current_version_answer_completes_assigned_student_recheck(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _create_review_required_difference(database, seeded_ids)
    with database.session_factory.begin() as session:
        non_target_question = session.scalar(
            select(QuestionGovernance)
            .join(Question, QuestionGovernance.question_id == Question.id)
            .where(Question.source_id == "Q-0002")
        )
        assert non_target_question is not None
        non_target_question.default_pool_eligible = False
    teacher_headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="student-recheck-completion",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=teacher_headers,
    ).json()[0]
    assert (
        client.post(
            f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
            "/acknowledge",
            json={"course_id": seeded_ids["course_id"]},
            headers=teacher_headers,
        ).status_code
        == 201
    )
    disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "student-recheck-completion-plan",
            "action": "student_recheck",
        },
        headers=teacher_headers,
    )
    assert disposition.status_code == 201
    assert (
        client.post(
            f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
            "/student-recheck-assignments",
            json={
                "course_id": seeded_ids["course_id"],
                "disposition_id": disposition.json()["id"],
                "client_event_id": "student-recheck-completion-assignment",
                "due_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
            },
            headers=teacher_headers,
        ).status_code
        == 201
    )
    created_session = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert created_session.status_code == 201
    assembled = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": created_session.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert assembled.status_code == 200
    question_source_id = assembled.json()["question_source_ids"][0]
    assert question_source_id == "Q-0001"
    answered = client.post(
        f"/api/v1/learning/sessions/{created_session.json()['id']}/attempts",
        json={
            "client_event_id": "student-recheck-completion-answer",
            "stage_attempt_id": assembled.json()["stage_attempt_id"],
            "question_source_id": question_source_id,
            "response": "A",
        },
    )

    assert answered.status_code == 201
    assert answered.json()["correct"] is True
    with database.session_factory() as session:
        assignment = session.scalar(select(MasteryInheritanceRecheckAssignment))
        assert assignment is not None
        assert assignment.status == "completed"
        assert assignment.completed_at is not None
        assert assignment.completion_attempt_id == answered.json()["id"]
    teacher_plans = client.get(
        "/api/v1/teacher/mastery-inheritance-rechecks",
        params={"course_id": seeded_ids["course_id"]},
        headers=teacher_headers,
    )
    assert teacher_plans.status_code == 200
    assert teacher_plans.json()[0]["completed_learner_count"] == 1
    assert teacher_plans.json()[0]["cancelled_learner_count"] == 0
    student_tasks = client.get(
        "/api/v1/learning/recheck-assignments",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert student_tasks.status_code == 200
    assert student_tasks.json()[0]["status"] == "completed"
    assert student_tasks.json()[0]["target_url"] is None


def test_a1_recheck_never_reappears_or_completes_under_same_version_a2(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _assign_student_recheck(
        client,
        database,
        seeded_ids,
        label="same-version-a2",
    )
    with database.session_factory.begin() as session:
        first_binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert first_binding is not None
        first_binding.status = "retired"
        session.add(
            CoursePathContentBinding(
                course_id=first_binding.course_id,
                path_type="course_current",
                content_version_id=first_binding.content_version_id,
                status="active",
            )
        )

    assert client.get(
        "/api/v1/learning/recheck-assignments",
        params={"course_id": seeded_ids["course_id"]},
    ).json() == []
    created_session = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert created_session.status_code == 201
    assembled = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": created_session.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert assembled.status_code == 200
    answered = client.post(
        f"/api/v1/learning/sessions/{created_session.json()['id']}/attempts",
        json={
            "client_event_id": "same-version-a2-answer",
            "stage_attempt_id": assembled.json()["stage_attempt_id"],
            "question_source_id": assembled.json()["question_source_ids"][0],
            "response": "A",
        },
    )
    assert answered.status_code == 201
    with database.session_factory() as session:
        assignment = session.scalar(select(MasteryInheritanceRecheckAssignment))
        assert assignment is not None
        assert assignment.status == "assigned"
        assert assignment.completion_attempt_id is None


def test_unassigned_a1_student_recheck_never_becomes_ready_or_assignable_under_a2(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """A teacher decision from A1 cannot be re-used after A1 -> B1 -> A2."""
    _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="unassigned-a1-a2",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    acknowledged = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert acknowledged.status_code == 201
    disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "unassigned-a1-a2-disposition",
            "action": "student_recheck",
        },
        headers=headers,
    )
    assert disposition.status_code == 201

    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        review = session.scalar(select(MasteryInheritanceReview))
        stored_disposition = session.scalar(
            select(MasteryInheritanceReviewDisposition)
        )
        first_binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert course is not None
        assert review is not None
        assert stored_disposition is not None
        assert first_binding is not None
        assert review.course_path_binding_id == first_binding.id
        assert stored_disposition.course_path_binding_id == first_binding.id

        bridge_version = ContentVersion(
            label="test-bridge-b1",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/bridge.xlsx",
            source_assets="/fixture/bridge-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(bridge_version)
        session.flush()
        first_binding.status = "retired"
        course.current_content_version_id = bridge_version.id
        bridge_binding = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=bridge_version.id,
            status="active",
        )
        session.add(bridge_binding)
        session.flush()
        bridge_binding.status = "retired"
        course.current_content_version_id = seeded_ids["content_version_id"]
        fresh_a2 = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=seeded_ids["content_version_id"],
            status="active",
        )
        session.add(fresh_a2)
        session.flush()
        assert fresh_a2.id != first_binding.id
        assert review.course_path_binding_id == first_binding.id
        assert stored_disposition.course_path_binding_id == first_binding.id
        assert count_ready_student_rechecks_by_course(
            session,
            courses=[course],
        ) == {course.id: 0}

    plans = client.get(
        "/api/v1/teacher/mastery-inheritance-rechecks",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert plans.status_code == 200
    assert plans.json() == []
    rejected = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/student-recheck-assignments",
        json={
            "course_id": seeded_ids["course_id"],
            "disposition_id": disposition.json()["id"],
            "client_event_id": "unassigned-a1-a2-assignment",
            "due_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        },
        headers=headers,
    )
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == (
        "mastery_inheritance_recheck_assignment_conflict"
    )
    with database.session_factory() as session:
        assert session.scalar(select(MasteryInheritanceRecheckAssignmentRun)) is None


def test_a2_reopens_same_review_key_without_reusing_a1_disposition(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="a2-reopen-review",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    assert client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).status_code == 201
    a1_disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "a2-reopen-a1",
            "action": "student_recheck",
        },
        headers=headers,
    )
    assert a1_disposition.status_code == 201
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        a1 = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.status == "active",
            )
        )
        assert course is not None and a1 is not None
        bridge = ContentVersion(
            label="a2-reopen-bridge",
            workbook_sha256="1" * 64,
            assets_sha256="2" * 64,
            source_workbook="/fixture/a2-reopen-bridge.xlsx",
            source_assets="/fixture/a2-reopen-bridge-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(bridge)
        session.flush()
        a1.status = "retired"
        course.current_content_version_id = bridge.id
        b1 = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=bridge.id,
            status="active",
        )
        session.add(b1)
        session.flush()
        b1.status = "retired"
        course.current_content_version_id = seeded_ids["content_version_id"]
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )
    reopened = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert [item["review_key"] for item in reopened.json()] == [pending["review_key"]]
    a2_ack = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert a2_ack.status_code == 201
    with database.session_factory() as session:
        reviews = list(session.scalars(select(MasteryInheritanceReview)))
        dispositions = list(session.scalars(select(MasteryInheritanceReviewDisposition)))
        assert len(reviews) == 2
        assert len({review.course_path_binding_id for review in reviews}) == 2
        assert [item.id for item in dispositions] == [a1_disposition.json()["id"]]


def test_stale_review_writes_and_content_handoffs_fail_closed_after_a1_b1_a2(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """Teacher replay/new decisions cannot revive an A1 content handoff in A2."""
    _create_review_required_difference(database, seeded_ids)
    headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="stale-review-handoff",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    ).json()[0]
    acknowledged = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert acknowledged.status_code == 201
    original_disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "stale-review-handoff-a1",
            "action": "content_revision",
        },
        headers=headers,
    )
    assert original_disposition.status_code == 201

    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        first_binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert course is not None
        assert first_binding is not None
        bridge_version = ContentVersion(
            label="test-stale-handoff-b1",
            workbook_sha256="e" * 64,
            assets_sha256="f" * 64,
            source_workbook="/fixture/stale-handoff-b1.xlsx",
            source_assets="/fixture/stale-handoff-b1-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(bridge_version)
        session.flush()
        first_binding.status = "retired"
        course.current_content_version_id = bridge_version.id
        bridge_binding = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=bridge_version.id,
            status="active",
        )
        session.add(bridge_binding)
        session.flush()
        bridge_binding.status = "retired"
        course.current_content_version_id = seeded_ids["content_version_id"]
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )
        session.flush()
        assert count_ready_content_revision_handoffs_by_course(
            session,
            courses=[course],
        ) == {course.id: 0}
        disposition_count = int(
            session.scalar(select(func.count(MasteryInheritanceReviewDisposition.id)))
            or 0
        )
        audit_count = int(
            session.scalar(select(func.count(AuditEvent.id))) or 0
        )
        assignment_count = int(
            session.scalar(select(func.count(MasteryInheritanceRecheckAssignment.id)))
            or 0
        )

    handoffs = client.get(
        "/api/v1/teacher/mastery-inheritance-content-revision-handoffs",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert handoffs.status_code == 200
    assert handoffs.json() == []
    stale_replay = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/acknowledge",
        json={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    stale_new_disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "stale-review-handoff-a2-new",
            "action": "content_revision",
            "supersedes_disposition_id": original_disposition.json()["id"],
        },
        headers=headers,
    )

    assert stale_replay.status_code == 201
    assert stale_new_disposition.status_code == 409
    assert stale_new_disposition.json()["detail"]["code"] == (
        "mastery_inheritance_disposition_conflict"
    )
    with database.session_factory() as session:
        assert int(
            session.scalar(select(func.count(MasteryInheritanceReviewDisposition.id)))
            or 0
        ) == disposition_count
        assert int(session.scalar(select(func.count(AuditEvent.id))) or 0) == (
            audit_count + 1
        )
        assert int(
            session.scalar(select(func.count(MasteryInheritanceRecheckAssignment.id)))
            or 0
        ) == assignment_count


def test_superseding_student_recheck_plan_preserves_completed_assignment(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers, pending, disposition = _assign_student_recheck(
        client,
        database,
        seeded_ids,
        label="student-recheck-cancellation",
    )
    with database.session_factory.begin() as session:
        assignment = session.scalar(select(MasteryInheritanceRecheckAssignment))
        assert assignment is not None
        assignment.status = "completed"
        assignment.completed_at = datetime.now(UTC)
    corrected = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "student-recheck-cancellation-correction",
            "action": "content_revision",
            "supersedes_disposition_id": disposition["id"],
        },
        headers=headers,
    )

    assert corrected.status_code == 201
    with database.session_factory() as session:
        assignment = session.scalar(select(MasteryInheritanceRecheckAssignment))
        assert assignment is not None
        assert assignment.status == "completed"
        assert assignment.cancelled_at is None
        assert assignment.cancellation_reason_code is None
    student_tasks = client.get(
        "/api/v1/learning/recheck-assignments",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert student_tasks.status_code == 200
    assert student_tasks.json()[0]["status"] == "completed"
    assert student_tasks.json()[0]["target_url"] is None
    assert student_tasks.json()[0]["cancellation_reason_code"] is None


def test_superseding_student_recheck_plan_cancels_uncompleted_assignment(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers, pending, disposition = _assign_student_recheck(
        client,
        database,
        seeded_ids,
        label="student-recheck-disposition-cancellation",
    )
    corrected = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "student-recheck-disposition-cancellation-correction",
            "action": "content_revision",
            "supersedes_disposition_id": disposition["id"],
        },
        headers=headers,
    )

    assert corrected.status_code == 201
    with database.session_factory() as session:
        assignment = session.scalar(select(MasteryInheritanceRecheckAssignment))
        assert assignment is not None
        assert assignment.status == "cancelled"
        assert assignment.cancelled_at is not None
        assert assignment.cancellation_reason_code == "disposition_superseded"
    student_tasks = client.get(
        "/api/v1/learning/recheck-assignments",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert student_tasks.status_code == 200
    assert student_tasks.json()[0]["status"] == "cancelled"
    assert student_tasks.json()[0]["target_url"] is None
    assert student_tasks.json()[0]["cancellation_reason_code"] == "disposition_superseded"


def test_teacher_can_reassign_after_correcting_back_to_student_recheck(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers, pending, initial_disposition = _assign_student_recheck(
        client,
        database,
        seeded_ids,
        label="student-recheck-reassignment",
    )
    with database.session_factory() as session:
        initial_run = session.scalar(select(MasteryInheritanceRecheckAssignmentRun))
    assert initial_run is not None
    content_revision = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "student-recheck-reassignment-content-revision",
            "action": "content_revision",
            "supersedes_disposition_id": initial_disposition["id"],
        },
        headers=headers,
    )
    assert content_revision.status_code == 201
    renewed_disposition = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "student-recheck-reassignment-renewed",
            "action": "student_recheck",
            "supersedes_disposition_id": content_revision.json()["id"],
        },
        headers=headers,
    )
    assert renewed_disposition.status_code == 201

    ready = client.get(
        "/api/v1/teacher/mastery-inheritance-rechecks",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )
    assert ready.status_code == 200
    assert ready.json() == [
        {
            "review_key": pending["review_key"],
            "disposition_id": renewed_disposition.json()["id"],
            "source_content_version_label": "test-v0",
            "target_content_version_label": "test-v1",
            "target_knowledge_point_name": "KP-01-001",
            "reason_code": "mapping_requires_review",
            "eligible_learner_count": 1,
            "assigned_learner_count": 0,
            "completed_learner_count": 0,
            "cancelled_learner_count": 0,
            "due_at": None,
            "status": "ready_to_assign",
        }
    ]
    reassigned = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/student-recheck-assignments",
        json={
            "course_id": seeded_ids["course_id"],
            "disposition_id": renewed_disposition.json()["id"],
            "client_event_id": "student-recheck-reassignment-new-assignment",
            "due_at": (datetime.now(UTC) + timedelta(days=14)).isoformat(),
        },
        headers=headers,
    )
    assert reassigned.status_code == 201
    assert reassigned.json()["disposition_id"] == renewed_disposition.json()["id"]
    assert reassigned.json()["id"] != initial_run.id

    with database.session_factory() as session:
        runs = {
            run.review_disposition_id: run
            for run in session.scalars(select(MasteryInheritanceRecheckAssignmentRun))
        }
        assignments = {
            assignment.assignment_run_id: assignment
            for assignment in session.scalars(
                select(MasteryInheritanceRecheckAssignment)
            )
        }
    assert len(runs) == 2
    assert runs[initial_disposition["id"]].id == initial_run.id
    assert runs[renewed_disposition.json()["id"]].id == reassigned.json()["id"]
    assert assignments[initial_run.id].status == "cancelled"
    assert (
        assignments[initial_run.id].cancellation_reason_code
        == "disposition_superseded"
    )
    assert assignments[reassigned.json()["id"]].status == "assigned"
    assert assignments[reassigned.json()["id"]].cancellation_reason_code is None


def test_teacher_can_read_course_scoped_disposition_history_without_student_data(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    headers, pending, disposition = _assign_student_recheck(
        client,
        database,
        seeded_ids,
        label="disposition-history",
    )
    corrected = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/dispositions",
        json={
            "course_id": seeded_ids["course_id"],
            "client_event_id": "disposition-history-correction",
            "action": "content_revision",
            "supersedes_disposition_id": disposition["id"],
        },
        headers=headers,
    )
    assert corrected.status_code == 201

    history = client.get(
        "/api/v1/teacher/mastery-inheritance-disposition-history",
        params={"course_id": seeded_ids["course_id"]},
        headers=headers,
    )

    assert history.status_code == 200
    history_body = history.json()
    assert history_body[0]["dispositions"][0]["recheck_assignment"]["due_at"]
    assert history_body == [
        {
            "review_key": pending["review_key"],
            "source_content_version_label": "test-v0",
            "target_content_version_label": "test-v1",
            "target_knowledge_point_name": "KP-01-001",
            "reason_code": "mapping_requires_review",
            "dispositions": [
                {
                    "action": "student_recheck",
                    "note": None,
                    "status": "superseded",
                    "decided_at": disposition["decided_at"],
                    "recheck_assignment": {
                        "due_at": history_body[0]["dispositions"][0][
                            "recheck_assignment"
                        ]["due_at"],
                        "eligible_learner_count": 1,
                        "assigned_learner_count": 1,
                        "completed_learner_count": 0,
                        "cancelled_learner_count": 1,
                        "cancellation_reason_codes": ["disposition_superseded"],
                    },
                },
                {
                    "action": "content_revision",
                    "note": None,
                    "status": "current",
                    "decided_at": corrected.json()["decided_at"],
                    "recheck_assignment": None,
                },
            ],
        }
    ]
    serialized = json.dumps(history.json())
    with database.session_factory() as session:
        student_id = session.scalar(
            select(AccessToken.user_id).where(AccessToken.label == "pytest")
        )
    assert student_id is not None
    assert student_id not in serialized
    assert "mastery" not in serialized
    assert "response" not in serialized

    anonymous = client.get(
        "/api/v1/teacher/mastery-inheritance-disposition-history",
        params={"course_id": seeded_ids["course_id"]},
    )
    other_course_headers = _teacher_headers(
        client,
        database,
        course_id="not-the-review-course",
        label="disposition-history-other-course",
    )
    other_course = client.get(
        "/api/v1/teacher/mastery-inheritance-disposition-history",
        params={"course_id": seeded_ids["course_id"]},
        headers=other_course_headers,
    )
    assert anonymous.status_code == 403
    assert other_course.status_code == 403


def test_course_pointer_rollback_cancels_uncompleted_student_recheck_assignments(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _assign_student_recheck(
        client,
        database,
        seeded_ids,
        label="student-recheck-version-cancellation",
    )
    with database.session_factory.begin() as session:
        admin_role = session.scalar(select(Role).where(Role.code == "admin"))
        if admin_role is None:
            admin_role = Role(code="admin", name="系统管理员")
            session.add(admin_role)
            session.flush()
        admin = User(display_name="复核回滚管理员")
        session.add(admin)
        session.flush()
        session.add(
            UserRole(
                user_id=admin.id,
                role_id=admin_role.id,
                scope_type="system",
                scope_id=None,
            )
        )
        session.flush()
        review = session.scalar(select(MasteryInheritanceReview))
        assert review is not None
        rollback_content_version(
            session,
            course_id=seeded_ids["course_id"],
            target_content_version_id=review.source_content_version_id,
            actor_id=admin.id,
            reason="复核任务的目标版本已不再是当前课程版本。",
        )

    with database.session_factory() as session:
        assignment = session.scalar(select(MasteryInheritanceRecheckAssignment))
        assert assignment is not None
        assert assignment.status == "cancelled"
        assert assignment.cancelled_at is not None
        assert assignment.cancellation_reason_code == "target_version_not_current"


def test_other_course_teacher_cannot_list_or_create_student_recheck_assignments(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _create_review_required_difference(database, seeded_ids)
    allowed_headers = _teacher_headers(
        client,
        database,
        course_id=seeded_ids["course_id"],
        label="recheck-owner",
    )
    pending = client.get(
        "/api/v1/teacher/mastery-inheritance-reviews",
        params={"course_id": seeded_ids["course_id"]},
        headers=allowed_headers,
    ).json()[0]
    other_headers = _teacher_headers(
        client,
        database,
        course_id="not-the-review-course",
        label="recheck-other-course",
    )

    denied_list = client.get(
        "/api/v1/teacher/mastery-inheritance-rechecks",
        params={"course_id": seeded_ids["course_id"]},
        headers=other_headers,
    )
    denied_create = client.post(
        f"/api/v1/teacher/mastery-inheritance-reviews/{pending['review_key']}"
        "/student-recheck-assignments",
        json={
            "course_id": seeded_ids["course_id"],
            "disposition_id": "not-a-real-disposition",
            "client_event_id": "cross-course-recheck-assignment",
            "due_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        },
        headers=other_headers,
    )

    assert denied_list.status_code == 403
    assert denied_create.status_code == 403
    with database.session_factory() as session:
        assert session.scalar(select(MasteryInheritanceRecheckAssignmentRun)) is None
