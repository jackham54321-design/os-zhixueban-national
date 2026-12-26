from __future__ import annotations

import json
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from os_agent_system.core.database import Database
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity.cli import build_parser
from os_agent_system.modules.identity.deletion import (
    _remaining_deletion_rows,
    build_deletion_plan,
    build_deletion_queue,
    build_privacy_tombstone_ledger,
    mark_deletion_completed,
    write_deletion_plan,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.identity.provisioning import (
    activate_access_token,
    prepare_preview_participant,
    prepare_release_actor,
    prepare_student_participant,
    prepare_teacher_operator,
    write_participant_credentials,
    write_release_actor_receipt,
)
from os_agent_system.modules.learning.models import (
    LearningSession,
    QuestionAttempt,
    QuestionGradingReviewDecision,
    StageAttempt,
)
from os_agent_system.modules.pilot.models import (
    DataDeletionRequest,
    subject_tombstone_sha256,
)

TEST_PEPPER = "provisioning-test-pepper-0123456789abcdef"


def test_preview_cli_requires_a_canonical_content_version_id() -> None:
    parser = build_parser()
    arguments = parser.parse_args(
        [
            "provision-preview",
            "--course-code",
            "OS-PILOT",
            "--course-title",
            "操作系统课程智能体试用",
            "--content-version-id",
            "11111111-1111-4111-8111-111111111111",
            "--token-label",
            "owner-preview",
            "--credential-output",
            "/root/os-agent-credentials/owner-preview.json",
        ]
    )

    assert arguments.content_version_id == "11111111-1111-4111-8111-111111111111"
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "provision-preview",
                "--course-code",
                "OS-PILOT",
                "--course-title",
                "操作系统课程智能体试用",
                "--content-version-id",
                "not-a-version-id",
                "--token-label",
                "owner-preview",
                "--credential-output",
                "/root/os-agent-credentials/owner-preview.json",
            ]
        )


def test_prepare_preview_participant_creates_exact_dual_scope_and_digest(
    database: Database,
    tmp_path: Path,
) -> None:
    content_version_id = "11111111-1111-4111-8111-111111111111"
    with database.session_factory.begin() as session:
        credential = prepare_preview_participant(
            session,
            course_code="OS-PILOT",
            course_title="操作系统课程智能体试用",
            cohort_code="owner-preview",
            content_version_id=content_version_id,
            token_label="owner-preview",
            expires_at=datetime.now(UTC) + timedelta(days=14),
            token_pepper=TEST_PEPPER,
        )

    output = tmp_path / "owner-preview.json"
    write_participant_credentials(output, credential)
    with database.session_factory() as session:
        bindings = list(
            session.execute(
                select(Role.code, UserRole.scope_type, UserRole.scope_id)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == credential.user_id)
                .order_by(Role.code)
            ).tuples()
        )
        access_token = session.get(AccessToken, credential.access_token_id)

    assert bindings == [
        ("content_previewer", "content_version", content_version_id),
        ("student", "course", bindings[1][2]),
    ]
    assert access_token is not None
    assert credential.access_token not in access_token.token_digest
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_participant_credentials(output, credential)


def test_preview_role_can_bind_an_exact_content_version(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="preview:scope-contract")
        role = Role(code="content_previewer", name="内容预览者")
        version = ContentVersion(
            label="preview-v1",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="/fixture/preview.xlsx",
            source_assets="/fixture/preview-assets",
            status="approved",
            validation_status="ready",
            teacher_approved=True,
        )
        session.add_all([user, role, version])
        session.flush()
        session.add(
            UserRole(
                user_id=user.id,
                role_id=role.id,
                scope_type="content_version",
                scope_id=version.id,
            )
        )

    with database.session_factory() as session:
        binding = session.scalar(
            select(UserRole)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == user.id,
                Role.code == "content_previewer",
            )
        )

    assert binding is not None
    assert binding.scope_type == "content_version"
    assert binding.scope_id == version.id


def test_prepare_student_participant_stores_only_token_digest(
    database: Database,
) -> None:
    expires_at = datetime.now(UTC) + timedelta(days=14)

    with database.session_factory.begin() as session:
        credential = prepare_student_participant(
            session,
            course_code="OS-PILOT",
            course_title="操作系统课程智能体试用",
            cohort_code="pilot-01",
            token_label="student-001",
            expires_at=expires_at,
            token_pepper=TEST_PEPPER,
        )

    with database.session_factory() as session:
        user = session.get(User, credential.user_id)
        access_token = session.get(AccessToken, credential.access_token_id)
        course = session.scalar(select(Course).where(Course.code == "OS-PILOT"))
        role = session.scalar(select(Role).where(Role.code == "student"))
        enrollment = session.scalar(
            select(Enrollment).where(Enrollment.user_id == credential.user_id)
        )
        user_role = session.scalar(
            select(UserRole).where(UserRole.user_id == credential.user_id)
        )

    assert credential.access_token.startswith("osa_")
    assert user is not None
    assert user.display_name is None
    assert user.external_subject is not None
    assert user.external_subject.startswith("pilot:")
    assert access_token is not None
    assert access_token.status == "pending"
    assert access_token.token_digest != credential.access_token
    assert credential.access_token not in access_token.token_digest
    assert course is not None
    assert role is not None
    assert enrollment is not None
    assert enrollment.course_id == course.id
    assert enrollment.cohort_code == "pilot-01"
    assert user_role is not None
    assert user_role.role_id == role.id


def test_write_credentials_is_exclusive_and_owner_readable(
    database: Database,
    tmp_path: Path,
) -> None:
    with database.session_factory.begin() as session:
        credential = prepare_student_participant(
            session,
            course_code="OS-PILOT",
            course_title="操作系统课程智能体试用",
            cohort_code=None,
            token_label="student-001",
            expires_at=datetime.now(UTC) + timedelta(days=14),
            token_pepper=TEST_PEPPER,
        )

    output = tmp_path / "student-001.json"
    write_participant_credentials(output, credential)

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["participant_id"] == credential.user_id
    assert payload["access_token"] == credential.access_token
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_participant_credentials(output, credential)


def test_activate_access_token_only_activates_pending_record(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        credential = prepare_student_participant(
            session,
            course_code="OS-PILOT",
            course_title="操作系统课程智能体试用",
            cohort_code=None,
            token_label="student-001",
            expires_at=datetime.now(UTC) + timedelta(days=14),
            token_pepper=TEST_PEPPER,
        )

    with database.session_factory.begin() as session:
        activate_access_token(session, credential.access_token_id)

    with database.session_factory() as session:
        access_token = session.get(AccessToken, credential.access_token_id)
        assert access_token is not None
        assert access_token.status == "active"

    with (
        database.session_factory.begin() as session,
        pytest.raises(ValueError, match="not pending"),
    ):
        activate_access_token(session, credential.access_token_id)


def test_deletion_plan_is_read_only_and_lists_non_cascade_rows(
    database: Database,
    tmp_path: Path,
) -> None:
    with database.session_factory.begin() as session:
        credential = prepare_student_participant(
            session,
            course_code="OS-PILOT",
            course_title="操作系统课程智能体试用",
            cohort_code=None,
            token_label="student-001",
            expires_at=datetime.now(UTC) + timedelta(days=14),
            token_pepper=TEST_PEPPER,
        )
        request = DataDeletionRequest(
            user_id=credential.user_id,
            subject_tombstone_sha256=subject_tombstone_sha256(
                credential.user_id
            ),
        )
        version = ContentVersion(
            label="deletion-fixture",
            workbook_sha256="a" * 64,
            assets_sha256="b" * 64,
            source_workbook="/fixture/content.xlsx",
            source_assets="/fixture/assets",
        )
        session.add_all([request, version])
        session.flush()
        session.add(
            AiInteraction(
                user_id=credential.user_id,
                content_version_id=version.id,
                purpose="wrong_answer_analysis",
                provider="qwen",
                model_name="fixture-model",
                prompt_version="fixture-v1",
                input_hash="c" * 64,
                output_text="participant-specific feedback",
            )
        )
        session.add(
            AuditEvent(
                actor_user_id=None,
                action="operator_participant_disabled",
                outcome="success",
                resource_type="user",
                resource_id=credential.user_id,
                request_id="44444444-4444-4444-4444-444444444444",
            )
        )
        request_id = request.id

    with database.session_factory.begin() as session:
        plan = build_deletion_plan(session, request_id)

    assert plan["status"] == "review_required"
    assert plan["irreversible_action_performed"] is False
    assert plan["request"]["id"] == request_id
    assert plan["request"]["user_id"] == credential.user_id
    assert plan["manual_steps"]["data_deletion_requests"] == 1
    assert plan["content_erasure_rows"]["ai_interactions"] == 1
    assert "ai_interactions" not in plan["set_null_rows"]
    assert plan["set_null_rows"]["audit_events.resource_id"] == 1
    assert plan["cascade_rows"]["access_tokens"] == 1
    assert plan["cascade_rows"]["enrollments"] == 1
    assert plan["cascade_rows"]["user_roles"] == 1

    with database.session_factory() as session:
        assert session.get(DataDeletionRequest, request_id) is not None
        assert session.get(User, credential.user_id) is not None

    output = tmp_path / "deletion-plan.json"
    write_deletion_plan(output, plan)
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_deletion_plan(output, plan)


def test_review_qa_authorization_blocks_deletion_before_fk_surprise(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        credential = prepare_student_participant(
            session,
            course_code="DELETE-QA",
            course_title="删除测试",
            cohort_code=None,
            token_label="delete-qa",
            expires_at=datetime.now(UTC) + timedelta(days=1),
            token_pepper=TEST_PEPPER,
        )
        course = session.scalar(select(Course).where(Course.code == "DELETE-QA"))
        assert course is not None
        version = ContentVersion(
            label="delete-qa-v1", workbook_sha256="a" * 64,
            assets_sha256="b" * 64, source_workbook="/fixture/delete.xlsx",
            source_assets="/fixture/delete-assets",
        )
        session.add(version)
        session.flush()
        course.current_content_version_id = version.id
        binding = CoursePathContentBinding(
            course_id=course.id, path_type="course_current",
            content_version_id=version.id, status="active",
        )
        session.add(binding)
        session.flush()
        session.add(
            ContentReviewQaAuthorization(
                user_id=credential.user_id, course_id=course.id,
                course_path_binding_id=binding.id, content_version_id=version.id,
                intended_delta_sha256="c" * 64,
                expires_at=datetime.now(UTC) + timedelta(days=1), status="active",
            )
        )
        request = DataDeletionRequest(
            user_id=credential.user_id,
            subject_tombstone_sha256=subject_tombstone_sha256(credential.user_id),
        )
        session.add(request)
        session.flush()
        request_id, user_id = request.id, credential.user_id

    with database.session_factory.begin() as session:
        plan = build_deletion_plan(session, request_id)
        assert plan["blocking_references"]["content_review_qa_authorizations"] == 1
        assert _remaining_deletion_rows(session, user_id)["content_review_qa_authorizations"] == 1
        with pytest.raises(ValueError, match="participant data remains"):
            mark_deletion_completed(session, request_id, evidence_path=Path("/missing"))
        authorization = session.scalar(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.user_id == user_id
            )
        )
        assert authorization is not None
        session.delete(authorization)
        session.flush()
        assert _remaining_deletion_rows(session, user_id)["content_review_qa_authorizations"] == 0


def test_deletion_plan_requires_a_pending_request(database: Database) -> None:
    with database.session_factory.begin() as session:
        credential = prepare_student_participant(
            session,
            course_code="OS-PILOT",
            course_title="操作系统课程智能体试用",
            cohort_code=None,
            token_label="student-001",
            expires_at=datetime.now(UTC) + timedelta(days=14),
            token_pepper=TEST_PEPPER,
        )
        request = DataDeletionRequest(
            user_id=credential.user_id,
            subject_tombstone_sha256=subject_tombstone_sha256(
                credential.user_id
            ),
            status="completed",
            completed_at=datetime.now(UTC),
        )
        session.add(request)
        session.flush()
        request_id = request.id

    with (
        database.session_factory.begin() as session,
        pytest.raises(ValueError, match="not pending"),
    ):
        build_deletion_plan(session, request_id)


def test_teacher_grading_decision_blocks_deletion_plan_and_completion(
    database: Database,
    tmp_path: Path,
) -> None:
    evidence = tmp_path / "manual-erasure-receipt.json"
    evidence.write_text('{"status":"verified"}', encoding="utf-8")
    evidence.chmod(0o600)
    with database.session_factory.begin() as session:
        teacher = User(display_name="待删除评分教师")
        course = Course(code="OS-DELETE-GRADING", title="删除评分引用")
        version = ContentVersion(
            label="delete-grading-v1",
            workbook_sha256="a" * 64,
            assets_sha256="b" * 64,
            source_workbook="/fixture/delete-grading.xlsx",
            source_assets="/fixture/delete-grading-assets",
        )
        session.add_all([teacher, course, version])
        session.flush()
        learning_session = LearningSession(
            user_id=teacher.id,
            course_id=course.id,
            content_version_id=version.id,
        )
        session.add(learning_session)
        session.flush()
        stage = StageAttempt(
            session_id=learning_session.id,
            user_id=teacher.id,
            course_id=course.id,
            content_version_id=version.id,
            stage_source_id="STG-DELETE-1",
            blueprint_source_id="TB-DELETE-1",
            attempt_number=1,
            random_seed=1,
            question_source_ids=["Q-DELETE-1"],
        )
        session.add(stage)
        session.flush()
        attempt = QuestionAttempt(
            session_id=learning_session.id,
            user_id=teacher.id,
            course_id=course.id,
            content_version_id=version.id,
            stage_attempt_id=stage.id,
            stage_source_id=stage.stage_source_id,
            question_source_id="Q-DELETE-1",
            knowledge_point_source_ids=[],
            response="answer",
            correct=True,
            score=1.0,
            confidence=None,
            scoring_method="teacher_approved_model_score",
            scoring_version="rubric-grading-v1",
            scoring_evidence={},
            review_status="teacher_approved",
            client_event_id="delete-grading-attempt",
            result_snapshot={},
        )
        session.add(attempt)
        session.flush()
        session.add(
            QuestionGradingReviewDecision(
                question_attempt_id=attempt.id,
                course_id=course.id,
                teacher_user_id=teacher.id,
                decision="approve_score",
                provisional_score=1.0,
                final_score=1.0,
                reason="评分依据完整。",
                request_id="delete-grading-decision",
            )
        )
        request = DataDeletionRequest(
            user_id=teacher.id,
            subject_tombstone_sha256=subject_tombstone_sha256(teacher.id),
        )
        session.add(request)
        session.flush()
        request_id = request.id

    with database.session_factory.begin() as session:
        plan = build_deletion_plan(session, request_id)
        assert plan["blocking_references"]["question_grading_review_decisions"] == 1
        remaining = _remaining_deletion_rows(session, teacher.id)
        assert remaining["question_grading_review_decisions"] == 1
        with pytest.raises(ValueError, match="participant data remains"):
            mark_deletion_completed(session, request_id, evidence_path=evidence)


@pytest.mark.parametrize("open_status", ["pending", "in_progress"])
def test_deletion_queue_surfaces_due_and_overdue_requests(
    database: Database,
    open_status: str,
) -> None:
    now = datetime.now(UTC)
    with database.session_factory.begin() as session:
        session.add_all(
            [
                DataDeletionRequest(
                    user_id="11111111-1111-1111-1111-111111111111",
                    subject_tombstone_sha256=subject_tombstone_sha256(
                        "11111111-1111-1111-1111-111111111111"
                    ),
                    requested_at=now - timedelta(days=8),
                    status=open_status,
                ),
                DataDeletionRequest(
                    user_id="22222222-2222-2222-2222-222222222222",
                    subject_tombstone_sha256=subject_tombstone_sha256(
                        "22222222-2222-2222-2222-222222222222"
                    ),
                    requested_at=now - timedelta(days=2),
                ),
            ]
        )

    with database.session_factory() as session:
        queue = build_deletion_queue(session, now=now)
        ledger = build_privacy_tombstone_ledger(
            session,
            database_identity={
                "current_database": "os_agent",
                "current_user": "os_agent_privacy",
                "session_user": "os_agent_privacy",
                "inet_server_addr": "127.0.0.1",
                "inet_server_port": 5432,
                "cluster_name": "os-agent-production-lhins-fkzfrlxk",
            },
            now=now,
        )

    assert queue["pending_count"] == 2
    assert queue["overdue_count"] == 1
    assert [item["sla_status"] for item in queue["requests"]] == [
        "overdue",
        "due",
    ]
    assert len(ledger["entries"]) == 2
    assert {item["subject_sha256"] for item in ledger["entries"]} == {
        subject_tombstone_sha256(
            "11111111-1111-1111-1111-111111111111"
        ),
        subject_tombstone_sha256(
            "22222222-2222-2222-2222-222222222222"
        ),
    }


def test_completion_marker_requires_external_erasure_and_binds_evidence(
    database: Database,
    tmp_path: Path,
) -> None:
    evidence = tmp_path / "manual-erasure-receipt.json"
    evidence.write_text('{"status":"verified"}', encoding="utf-8")
    evidence.chmod(0o600)
    with database.session_factory.begin() as session:
        request = DataDeletionRequest(
            user_id="33333333-3333-3333-3333-333333333333",
            subject_tombstone_sha256=subject_tombstone_sha256(
                "33333333-3333-3333-3333-333333333333"
            ),
        )
        session.add(request)
        session.flush()
        request_id = request.id

    with database.session_factory.begin() as session:
        completed = mark_deletion_completed(
            session,
            request_id,
            evidence_path=evidence,
            now=datetime.now(UTC),
        )

    assert completed.status == "completed"
    assert completed.completed_at is not None
    assert completed.completion_evidence_sha256 is not None
    assert len(completed.completion_evidence_sha256) == 64
    assert completed.user_id != "33333333-3333-3333-3333-333333333333"
    assert completed.subject_tombstone_sha256 == subject_tombstone_sha256(
        "33333333-3333-3333-3333-333333333333"
    )


def test_prepare_teacher_operator_is_course_scoped_and_pending(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        credential = prepare_teacher_operator(
            session,
            course_code="OS-PILOT",
            course_title="操作系统课程智能体试用",
            token_label="teacher-preview",
            expires_at=datetime.now(UTC) + timedelta(days=7),
            token_pepper=TEST_PEPPER,
        )

    with database.session_factory() as session:
        user = session.get(User, credential.user_id)
        access_token = session.get(AccessToken, credential.access_token_id)
        role = session.scalar(select(Role).where(Role.code == "teacher"))
        user_role = session.scalar(
            select(UserRole).where(UserRole.user_id == credential.user_id)
        )
        course = session.scalar(select(Course).where(Course.code == "OS-PILOT"))

    assert credential.role_code == "teacher"
    assert user is not None and user.external_subject is not None
    assert user.external_subject.startswith("operator:")
    assert access_token is not None and access_token.status == "pending"
    assert role is not None
    assert user_role is not None
    assert user_role.role_id == role.id
    assert user_role.scope_type == "course"
    assert course is not None
    assert user_role.scope_id == course.id


def test_prepare_release_actor_is_system_scoped_and_has_no_login_token(
    database: Database,
    tmp_path: Path,
) -> None:
    with database.session_factory.begin() as session:
        actor = prepare_release_actor(session, label="production-release")

    with database.session_factory() as session:
        user = session.get(User, actor.user_id)
        role = session.scalar(select(Role).where(Role.code == "admin"))
        user_role = session.scalar(
            select(UserRole).where(UserRole.user_id == actor.user_id)
        )
        tokens = list(
            session.scalars(
                select(AccessToken).where(AccessToken.user_id == actor.user_id)
            )
        )

    assert user is not None
    assert user.external_subject == "release:production-release"
    assert role is not None
    assert user_role is not None
    assert user_role.role_id == role.id
    assert user_role.scope_type == "system"
    assert user_role.scope_id is None
    assert tokens == []

    receipt = tmp_path / "release-actor.json"
    write_release_actor_receipt(receipt, actor)
    assert stat.S_IMODE(receipt.stat().st_mode) == 0o600
    assert json.loads(receipt.read_text(encoding="utf-8")) == {
        "external_subject": "release:production-release",
        "role_code": "admin",
        "scope_type": "system",
        "user_id": actor.user_id,
    }
