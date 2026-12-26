"""Real-role Python/SQL integration against a disposable PostgreSQL fixture."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from test_course_current_release_postgres import release_db  # noqa: F401

from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.materialization import content_materialization_sha256
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.learning.course_current_authority import (
    resolve_course_current_authority,
)
from os_agent_system.modules.release.database_api import (
    ReleaseDatabaseError,
    TransitionRequest,
    cancel_transition,
    execute_transition,
    prepare_transition,
)


@pytest.fixture
def release_case(release_db):  # noqa: F811 - pytest fixture imported from the shared PG installer
    with release_db.begin_nested():  # noqa: SIM117 - separate fixture rollback and ORM lifetime
        with Session(bind=release_db, join_transaction_mode="create_savepoint") as db:
            admin = User(external_subject="adapter-" + str(uuid4()))
            role = Role(code="admin", name="Fixture admin")
            course = Course(code="ADAPTER-" + str(uuid4()), title="Fixture course")
            old = ContentVersion(
                label="fixture-old",
                workbook_sha256="1" * 64,
                assets_sha256="2" * 64,
                source_workbook="fixture",
                source_assets="fixture",
                status="published",
                validation_status="ready",
                teacher_approved=False,
                validation_report={},
            )
            db.add_all([admin, role, course, old])
            db.flush()
            db.add(UserRole(user_id=admin.id, role_id=role.id, scope_type="system"))
            old.materialization_sha256 = content_materialization_sha256(db, old.id)
            root = Path(__file__).resolve().parents[2]
            staged = stage_content_package(
                db,
                root
                / "outputs/20260831-beginner-full-path-original"
                / "操作系统课程智能体_初学者原创全路径候选.xlsx",
                root / "outputs/20260831-beginner-full-path-original/assets",
                "adapter-original-candidate",
            )
            target = db.get(ContentVersion, staged.content_version_id)
            course.current_content_version_id = old.id
            active = CoursePathContentBinding(
                course_id=course.id,
                content_version_id=old.id,
                path_type="course_current",
                status="active",
                bound_by_user_id=admin.id,
            )
            draft = CoursePathContentBinding(
                course_id=course.id,
                content_version_id=target.id,
                path_type="course_current",
                status="draft",
                bound_by_user_id=admin.id,
            )
            db.add_all([active, draft])
            db.flush()
            request = TransitionRequest(
                operation="disable_course_current",
                release_id="disable-" + str(uuid4()),
                course_id=course.id,
                expected_pointer_version_id=old.id,
                expected_active_binding_id=active.id,
                expected_draft_binding_id=draft.id,
                source_content_version_id=old.id,
                target_content_version_id=target.id,
                workbook_sha256=target.workbook_sha256,
                assets_sha256=target.assets_sha256,
                materialization_sha256=target.materialization_sha256,
                approval_sha256=None,
                authorization_sha256="3" * 64,
                target_receipt_sha256="4" * 64,
                expires_at=datetime.now(UTC) + timedelta(hours=1),
                paired_prepared_id=None,
                request_id=str(uuid4()),
            )
            yield db, admin.id, request


def prepare(db, admin_id, request):
    with db.begin_nested():
        db.execute(text("SET LOCAL ROLE os_agent_release_prepare"))
        result = prepare_transition(
            db, request, publisher_user_id=admin_id, approved_by="fixture-owner"
        )
        db.execute(text("RESET ROLE"))
        return result


def execute(db, receipt, request_id):
    with db.begin_nested():
        db.execute(text("SET LOCAL ROLE os_agent_release"))
        result = execute_transition(
            db,
            prepared_id=receipt["prepared_id"],
            receipt_sha256=receipt["receipt_sha256"],
            request_id=request_id,
        )
        db.execute(text("RESET ROLE"))
        return result


@pytest.mark.parametrize("operation", ["publish_course_current", "enter_course_current_review"])
def test_real_candidate_python_adapters_publish_or_review_then_disable(release_case, operation):
    db, admin_id, request = release_case
    disable = prepare(db, admin_id, request)
    again = prepare(db, admin_id, request)
    assert again["replayed"] and again["prepared_id"] == disable["prepared_id"]
    assert hashlib.sha256(disable["receipt_json"].encode()).hexdigest() == disable["receipt_sha256"]
    assert json.loads(disable["receipt_json"])["prepared_id"] == disable["prepared_id"]
    positive = prepare(
        db,
        admin_id,
        replace(
            request,
            operation=operation,
            release_id="positive-" + str(uuid4()),
            authorization_sha256="5" * 64,
            request_id=str(uuid4()),
            paired_prepared_id=disable["prepared_id"],
        ),
    )
    event_id = str(uuid4())
    result = execute(db, positive, event_id)
    replay = execute(db, positive, event_id)
    assert result["state"] == "consumed" and replay["replayed"]
    for response in (result, replay):
        assert response["prepared_id"] == positive["prepared_id"]
        assert response["prepared_receipt_sha256"] == positive["receipt_sha256"]
        assert response["paired_prepared_id"] == disable["prepared_id"]
        assert response["paired_disable_receipt_sha256"] == disable["receipt_sha256"]
        assert response["paired_disable_state"] == "armed"
        assert response["paired_disable_binding_id"] == response["binding_id"]
    db.expire_all()
    course = db.get(Course, request.course_id)
    target = db.get(ContentVersion, request.target_content_version_id)
    assert not target.teacher_approved
    authority = resolve_course_current_authority(
        db,
        user_id=admin_id,
        course_id=course.id,
        path_type="beginner",
    )
    if operation == "publish_course_current":
        assert course.current_content_version_id == target.id and target.status == "published"
        assert authority.access_mode == "public"
    else:
        assert course.current_content_version_id is None and target.status == "staging"
    db.execute(
        text(
            "UPDATE release_prepared_authorizations "
            "SET expires_at=CURRENT_TIMESTAMP - INTERVAL '1 hour' "
            "WHERE id=:id"
        ),
        {"id": disable["prepared_id"]},
    )
    target.validation_status = "pending"
    db.get(User, admin_id).status = "disabled"
    course.status = "inactive"
    db.flush()
    disabled = execute(db, disable, str(uuid4()))
    assert disabled["state"] == "consumed"
    db.expire_all()
    assert db.get(Course, request.course_id).current_content_version_id is None
    remaining = db.scalars(
        select(CoursePathContentBinding).where(
            CoursePathContentBinding.course_id == request.course_id,
            CoursePathContentBinding.status.in_(["active", "draft"]),
        )
    ).all()
    assert remaining == []
    old_execution = execute(db, positive, event_id)
    assert old_execution["replayed"]
    assert old_execution["paired_disable_state"] == "consumed"


@pytest.mark.parametrize("drift", ["expiry", "actor", "hash", "receipt"])
def test_invalid_positive_never_moves_pointer_or_consumes_pair(release_case, drift):
    db, admin_id, request = release_case
    disable = prepare(db, admin_id, request)
    positive = prepare(
        db,
        admin_id,
        replace(
            request,
            operation="publish_course_current",
            release_id="publish-" + str(uuid4()),
            authorization_sha256="6" * 64,
            request_id=str(uuid4()),
            paired_prepared_id=disable["prepared_id"],
        ),
    )
    if drift == "actor":
        db.get(User, admin_id).status = "disabled"
        db.flush()
    elif drift == "hash":
        db.get(ContentVersion, request.target_content_version_id).materialization_sha256 = "0" * 64
        db.flush()
    elif drift == "receipt":
        positive = dict(positive, receipt_sha256="0" * 64)
    else:
        db.execute(
            text(
                "UPDATE release_prepared_authorizations "
                "SET expires_at=CURRENT_TIMESTAMP-INTERVAL '1 hour' "
                "WHERE id=:id"
            ),
            {"id": positive["prepared_id"]},
        )
    with pytest.raises(ReleaseDatabaseError), db.begin_nested():
        execute(db, positive, str(uuid4()))
    assert (
        db.get(Course, request.course_id).current_content_version_id
        == request.source_content_version_id
    )
    state = db.scalar(
        text("SELECT state FROM release_prepared_authorizations WHERE id=:id"),
        {"id": disable["prepared_id"]},
    )
    assert state == "prepared"


def test_pending_digest_and_cross_course_teacher_evidence_are_rejected(release_case):
    db, admin_id, request = release_case
    digest_request = replace(request, approval_sha256="8" * 64)
    with pytest.raises(ReleaseDatabaseError, match="authorization_conflict"):
        prepare(db, admin_id, digest_request)
    target = db.get(ContentVersion, request.target_content_version_id)
    target.teacher_approved = True
    db.add(
        AuditEvent(
            actor_user_id=admin_id,
            action="content.teacher_approved",
            outcome="succeeded",
            resource_type="content_version",
            resource_id=target.id,
            request_id=str(uuid4()),
            details={"approval_file_sha256": "8" * 64, "course_id": "another-course"},
        )
    )
    db.flush()
    with pytest.raises(ReleaseDatabaseError, match="authorization_conflict"):
        prepare(db, admin_id, digest_request)


@pytest.mark.parametrize("operation", ["restore_course_current", "rollback_course_current"])
@pytest.mark.parametrize("lifecycle", ["staging", "approved"])
def test_restore_and_rollback_cannot_first_publish_a_candidate(release_case, operation, lifecycle):
    db, admin_id, request = release_case
    db.get(ContentVersion, request.target_content_version_id).status = lifecycle
    db.flush()
    disable = prepare(db, admin_id, request)
    with pytest.raises(ReleaseDatabaseError, match="version_not_ready"):
        prepare(
            db,
            admin_id,
            replace(
                request,
                operation=operation,
                release_id=operation + str(uuid4()),
                authorization_sha256="c" * 64,
                request_id=str(uuid4()),
                paired_prepared_id=disable["prepared_id"],
            ),
        )


def test_cancel_is_exact_replay_and_does_not_touch_course(release_case):
    db, admin_id, request = release_case
    receipt = prepare(db, admin_id, request)
    event_id = str(uuid4())

    def cancel(event):
        with db.begin_nested():
            db.execute(text("SET LOCAL ROLE os_agent_release_prepare"))
            result = cancel_transition(db, prepared_id=receipt["prepared_id"], request_id=event)
            db.execute(text("RESET ROLE"))
            return result

    assert cancel(event_id)["state"] == "cancelled"
    assert cancel(event_id)["replayed"]
    with pytest.raises(ReleaseDatabaseError, match="request_conflict"):
        cancel(str(uuid4()))
    assert (
        db.get(Course, request.course_id).current_content_version_id
        == request.source_content_version_id
    )


def test_restore_after_disable_uses_fresh_binding_and_preserves_publication_history(release_case):
    db, admin_id, request = release_case
    disable = prepare(db, admin_id, request)
    positive = prepare(db, admin_id, replace(
        request, operation="publish_course_current", release_id="publish-" + str(uuid4()),
        authorization_sha256="7" * 64, request_id=str(uuid4()),
        paired_prepared_id=disable["prepared_id"],
    ))
    first = execute(db, positive, str(uuid4()))
    published_at = db.scalar(select(ContentVersion.published_at).where(
        ContentVersion.id == request.target_content_version_id,
    ))
    stop_event = str(uuid4())
    execute(db, disable, stop_event)
    restore_request = replace(
        request, release_id="new-disable-" + str(uuid4()), expected_pointer_version_id=None,
        expected_active_binding_id=None, expected_draft_binding_id=None,
        source_content_version_id=None, authorization_sha256="d" * 64, request_id=str(uuid4()),
    )
    new_disable = prepare(db, admin_id, restore_request)
    restore = prepare(db, admin_id, replace(
        restore_request, operation="restore_course_current", release_id="restore-" + str(uuid4()),
        authorization_sha256="e" * 64, request_id=str(uuid4()),
        paired_prepared_id=new_disable["prepared_id"],
    ))
    restored = execute(db, restore, str(uuid4()))
    assert restored["binding_id"] != first["binding_id"]
    assert execute(db, disable, stop_event)["replayed"]
    db.expire_all()
    assert (
        db.get(Course, request.course_id).current_content_version_id
        == request.target_content_version_id
    )
    assert db.get(ContentVersion, request.target_content_version_id).published_at == published_at


@pytest.mark.parametrize("approved_history", [False, True])
@pytest.mark.parametrize("draft_drift", [False, True])
def test_rollback_uses_new_generation_and_keeps_retired_generation_retired(
    release_case,
    approved_history,
    draft_drift,
):
    db, admin_id, request = release_case
    old = db.get(ContentVersion, request.source_content_version_id)
    old.validation_report = {
        "gates": {"source_integrity": "passed", "teacher_parameters": "passed"}
    }
    approval_hash = "9" * 64 if approved_history else None
    if approved_history:
        # Synthetic historical approval fixture, not approval of user content.
        old.teacher_approved = True
        db.add(
            AuditEvent(
                actor_user_id=admin_id,
                action="content.teacher_approved",
                outcome="succeeded",
                resource_type="content_version",
                resource_id=old.id,
                request_id=str(uuid4()),
                details={"approval_file_sha256": approval_hash, "course_id": request.course_id},
            )
        )
    db.flush()
    disable_b = prepare(db, admin_id, request)
    publish = prepare(
        db,
        admin_id,
        replace(
            request,
            operation="publish_course_current",
            release_id="publish-" + str(uuid4()),
            authorization_sha256="7" * 64,
            request_id=str(uuid4()),
            paired_prepared_id=disable_b["prepared_id"],
        ),
    )
    published = execute(db, publish, str(uuid4()))
    rollback_request = replace(
        request,
        release_id="disable-a2-" + str(uuid4()),
        expected_pointer_version_id=request.target_content_version_id,
        expected_active_binding_id=published["binding_id"],
        expected_draft_binding_id=None,
        source_content_version_id=request.target_content_version_id,
        target_content_version_id=old.id,
        workbook_sha256=old.workbook_sha256,
        assets_sha256=old.assets_sha256,
        materialization_sha256=old.materialization_sha256,
        approval_sha256=approval_hash,
        authorization_sha256="a" * 64,
        request_id=str(uuid4()),
    )
    disable_a2 = prepare(db, admin_id, rollback_request)
    rollback = prepare(
        db,
        admin_id,
        replace(
            rollback_request,
            operation="rollback_course_current",
            release_id="rollback-" + str(uuid4()),
            authorization_sha256="b" * 64,
            request_id=str(uuid4()),
            paired_prepared_id=disable_a2["prepared_id"],
        ),
    )
    if draft_drift:
        unexpected = ContentVersion(
            label="unexpected-draft",
            workbook_sha256="0" * 64,
            assets_sha256="0" * 64,
            source_workbook="fixture",
            source_assets="fixture",
            status="staging",
        )
        db.add(unexpected)
        db.flush()
        db.add(
            CoursePathContentBinding(
                course_id=request.course_id,
                path_type="course_current",
                content_version_id=unexpected.id,
                status="draft",
            )
        )
        db.flush()
        with pytest.raises(ReleaseDatabaseError, match="binding_drift"):
            execute(db, rollback, str(uuid4()))
        db.expire_all()
        assert (
            db.get(Course, request.course_id).current_content_version_id
            == request.target_content_version_id
        )
        return
    restored = execute(db, rollback, str(uuid4()))
    assert restored["binding_id"] not in {
        request.expected_active_binding_id,
        published["binding_id"],
    }
    db.expire_all()
    assert db.get(Course, request.course_id).current_content_version_id == old.id
    assert db.get(CoursePathContentBinding, request.expected_active_binding_id).status == "retired"
    assert db.get(CoursePathContentBinding, published["binding_id"]).status == "retired"
    with pytest.raises(ReleaseDatabaseError), db.begin_nested():
        execute(db, disable_b, str(uuid4()))
    assert db.get(Course, request.course_id).current_content_version_id == old.id
