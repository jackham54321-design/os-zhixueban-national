from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from test_release_authorization import (
    TEST_RELEASE_APPROVER,
    TEST_RELEASE_KEY_ID,
    TEST_RELEASE_PRIVATE_KEY,
    _authorization_payload,
)

from os_agent_system.core.database import Database
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content import revision_handoffs
from os_agent_system.modules.content.cli import (
    build_parser,
    revision_handoff_cli_binding,
)
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentRevisionHandoffBinding,
    ContentRevisionHandoffConsumption,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    KnowledgePoint,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.content.publisher import (
    ContentReleaseBlocked,
    publish_content_version,
)
from os_agent_system.modules.content.revision_handoffs import (
    ContentRevisionHandoffBindingBlocked,
    ContentRevisionHandoffConsumptionBlocked,
    bind_staged_content_revision_handoff,
    consume_content_revision_handoffs_for_publish,
    require_current_content_revision_handoff_for_publish,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceReview,
    MasteryInheritanceReviewDisposition,
)
from os_agent_system.modules.release.models import ReleaseConsumption


@pytest.fixture(autouse=True)
def _handoff_release_approval_trust(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trust = tmp_path / "release-approval-trust.json"
    trust.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source": "os-agent-release-approval-trust",
                "algorithm": "ed25519",
                "key_id": TEST_RELEASE_KEY_ID,
                "approver_id": TEST_RELEASE_APPROVER,
                "public_key_pem": TEST_RELEASE_PRIVATE_KEY.public_key().export_key(
                    format="PEM"
                ),
            }
        ),
        encoding="utf-8",
    )
    trust.chmod(0o600)
    monkeypatch.setenv("OS_AGENT_RELEASE_APPROVAL_TRUST_FILE", str(trust))


def _version(
    label: str,
    workbook_seed: str,
    *,
    status: str,
    teacher_approved: bool,
) -> ContentVersion:
    digest = hashlib.sha256(f"{label}:{workbook_seed}".encode()).hexdigest()
    assets = hashlib.sha256(f"{label}:{workbook_seed}:assets".encode()).hexdigest()
    return ContentVersion(
        label=label,
        workbook_sha256=digest,
        assets_sha256=assets,
        source_workbook=f"/fixture/{label}.xlsx",
        source_assets=f"/fixture/{label}-assets",
        status=status,
        validation_status="ready",
        validation_report={},
        teacher_approved=teacher_approved,
    )


def _content_author_role(session: object) -> Role:
    role = session.scalar(select(Role).where(Role.code == "content_author"))
    if role is None:
        role = Role(code="content_author", name="内容维护者")
        session.add(role)
        session.flush()
    return role


def _seed_current_handoff(database: Database, *, suffix: str = "one") -> dict[str, str]:
    with database.session_factory.begin() as session:
        author = User(display_name=f"内容维护者-{suffix}")
        author_role = _content_author_role(session)
        course = Course(code=f"OS-HANDOFF-{suffix}", title="内容修订交接测试")
        source = _version(f"v1.0-{suffix}", "a", status="published", teacher_approved=True)
        base = _version(f"v1.1-{suffix}", "b", status="published", teacher_approved=True)
        candidate = _version(
            f"v1.2-draft-{suffix}",
            "c",
            status="staging",
            teacher_approved=False,
        )
        session.add_all([author, course, source, base, candidate])
        session.flush()
        session.add(
            UserRole(
                user_id=author.id,
                role_id=author_role.id,
                scope_type="system",
                scope_id=None,
            )
        )
        session.add_all(
            [
                KnowledgePoint(
                    content_version_id=base.id,
                    source_id="KP-HANDOFF-01",
                    chapter="进程管理",
                    node_type="knowledge_point",
                    name="旧版知识点",
                    review_status="approved",
                ),
                KnowledgePoint(
                    content_version_id=candidate.id,
                    source_id="KP-HANDOFF-01",
                    chapter="进程管理",
                    node_type="knowledge_point",
                    name="修订版知识点",
                    review_status="approved",
                ),
            ]
        )
        session.flush()
        base.materialization_sha256 = content_materialization_sha256(session, base.id)
        candidate.materialization_sha256 = content_materialization_sha256(
            session,
            candidate.id,
        )
        course.current_content_version_id = base.id
        current_binding = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=base.id,
            status="active",
        )
        session.add(current_binding)
        session.flush()
        review = MasteryInheritanceReview(
            review_key=f"review-key-current-handoff-{suffix}",
            course_id=course.id,
            course_path_binding_id=current_binding.id,
            source_content_version_id=source.id,
            target_content_version_id=base.id,
            source_knowledge_point_source_id="KP-HANDOFF-01",
            target_knowledge_point_source_id="KP-HANDOFF-01",
            reason_code="substantive_change",
            rule_version="mapping-v1",
            reviewed_by_user_id=author.id,
        )
        session.add(review)
        session.flush()
        disposition = MasteryInheritanceReviewDisposition(
            review_id=review.id,
            course_id=course.id,
            course_path_binding_id=current_binding.id,
            client_event_id="content-revision-plan",
            action="content_revision",
            decided_by_user_id=author.id,
        )
        session.add(disposition)
        session.flush()
        return {
            "author_id": author.id,
            "course_id": course.id,
            "base_id": base.id,
            "candidate_id": candidate.id,
            "review_key": review.review_key,
            "disposition_id": disposition.id,
            "binding_id": current_binding.id,
        }


def _approve_candidate_for_publish(
    session: object,
    candidate_id: str,
    *,
    publisher_id: str,
) -> None:
    candidate = session.get(ContentVersion, candidate_id)
    assert candidate is not None
    candidate.teacher_approved = True
    candidate.status = "approved"
    candidate.created_by = publisher_id


def test_current_content_revision_handoff_binds_one_staged_candidate_idempotently(
    database: Database,
) -> None:
    seeded = _seed_current_handoff(database, suffix="stale")

    with database.session_factory.begin() as session:
        first = bind_staged_content_revision_handoff(
            session,
            course_id=seeded["course_id"],
            content_version_id=seeded["candidate_id"],
            review_key=seeded["review_key"],
            operator_user_id=seeded["author_id"],
        )
        replay = bind_staged_content_revision_handoff(
            session,
            course_id=seeded["course_id"],
            content_version_id=seeded["candidate_id"],
            review_key=seeded["review_key"],
            operator_user_id=seeded["author_id"],
        )
        binding_count = session.scalar(
            select(func.count()).select_from(ContentRevisionHandoffBinding)
        )
        audit_count = session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "content.revision_handoff_bound")
        )
        candidate = session.get(ContentVersion, seeded["candidate_id"])
        course = session.get(Course, seeded["course_id"])

    assert first.replayed is False
    assert replay.replayed is True
    assert replay.binding_id == first.binding_id
    assert first.review_disposition_id == seeded["disposition_id"]
    assert first.revision_base_content_version_id == seeded["base_id"]
    assert binding_count == 1
    assert audit_count == 1
    assert candidate is not None and candidate.status == "staging"
    assert course is not None and course.current_content_version_id == seeded["base_id"]


def test_handoff_binder_takes_course_current_lock_before_validation(
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seeded = _seed_current_handoff(database, suffix="advisory-lock")
    calls: list[tuple[str, str]] = []
    original = revision_handoffs.acquire_learning_path_authority_lock

    def record_lock(
        session: object,
        *,
        course_id: str,
        path_type: str,
    ) -> None:
        calls.append((course_id, path_type))
        original(session, course_id=course_id, path_type=path_type)  # type: ignore[arg-type]

    monkeypatch.setattr(
        revision_handoffs,
        "acquire_learning_path_authority_lock",
        record_lock,
    )
    with database.session_factory.begin() as session:
        bind_staged_content_revision_handoff(
            session,
            course_id=seeded["course_id"],
            content_version_id=seeded["candidate_id"],
            review_key=seeded["review_key"],
            operator_user_id=seeded["author_id"],
        )
    assert calls == [(seeded["course_id"], "course_current")]


def test_a1_content_handoff_binding_and_publish_preflight_reject_same_version_a2(
    database: Database,
) -> None:
    seeded = _seed_current_handoff(database, suffix="a1-b1-a2")
    with database.session_factory.begin() as session:
        bound = bind_staged_content_revision_handoff(
            session,
            course_id=seeded["course_id"],
            content_version_id=seeded["candidate_id"],
            review_key=seeded["review_key"],
            operator_user_id=seeded["author_id"],
        )
        course = session.get(Course, seeded["course_id"])
        first_binding = session.get(CoursePathContentBinding, seeded["binding_id"])
        assert course is not None
        assert first_binding is not None
        bridge = _version(
            "v1.1-bridge-a1-b1-a2",
            "bridge",
            status="published",
            teacher_approved=True,
        )
        session.add(bridge)
        session.flush()
        first_binding.status = "retired"
        course.current_content_version_id = bridge.id
        bridge_binding = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=bridge.id,
            status="active",
        )
        session.add(bridge_binding)
        session.flush()
        bridge_binding.status = "retired"
        course.current_content_version_id = seeded["base_id"]
        session.add(
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=seeded["base_id"],
                status="active",
            )
        )
        session.flush()
        with pytest.raises(ContentRevisionHandoffBindingBlocked) as stale_bind:
            bind_staged_content_revision_handoff(
                session,
                course_id=seeded["course_id"],
                content_version_id=seeded["candidate_id"],
                review_key=seeded["review_key"],
                operator_user_id=seeded["author_id"],
            )
        with pytest.raises(ContentRevisionHandoffBindingBlocked) as stale_publish:
            require_current_content_revision_handoff_for_publish(
                session,
                content_version_id=seeded["candidate_id"],
                course_id=seeded["course_id"],
            )
        assert session.get(ContentRevisionHandoffBinding, bound.binding_id) is not None

    assert {item.code for item in stale_bind.value.blockers} == {
        "revision_handoff_generation_not_current"
    }
    assert {item.code for item in stale_publish.value.blockers} == {
        "revision_handoff_generation_not_current"
    }


def test_binding_fails_closed_when_current_plan_or_course_pointer_drift(
    database: Database,
) -> None:
    seeded = _seed_current_handoff(database, suffix="superseded")
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded["course_id"])
        assert course is not None
        course.current_content_version_id = None
        with pytest.raises(ContentRevisionHandoffBindingBlocked) as stale:
            bind_staged_content_revision_handoff(
                session,
                course_id=seeded["course_id"],
                content_version_id=seeded["candidate_id"],
                review_key=seeded["review_key"],
                operator_user_id=seeded["author_id"],
            )
    assert {item.code for item in stale.value.blockers} == {
        "revision_handoff_base_not_current"
    }

    seeded = _seed_current_handoff(database)
    with database.session_factory.begin() as session:
        original = session.get(
            MasteryInheritanceReviewDisposition,
            seeded["disposition_id"],
        )
        assert original is not None
        session.add(
            MasteryInheritanceReviewDisposition(
                review_id=original.review_id,
                course_id=seeded["course_id"],
                course_path_binding_id=original.course_path_binding_id,
                client_event_id="content-revision-superseded",
                action="none",
                supersedes_disposition_id=original.id,
                decided_by_user_id=seeded["author_id"],
            )
        )
        session.flush()
        with pytest.raises(ContentRevisionHandoffBindingBlocked) as superseded:
            bind_staged_content_revision_handoff(
                session,
                course_id=seeded["course_id"],
                content_version_id=seeded["candidate_id"],
                review_key=seeded["review_key"],
                operator_user_id=seeded["author_id"],
            )
    assert {item.code for item in superseded.value.blockers} == {
        "revision_handoff_disposition_not_current"
    }


def test_binding_fails_closed_for_cross_course_unready_unchanged_or_unauthorized(
    database: Database,
) -> None:
    first = _seed_current_handoff(database, suffix="alpha")
    second = _seed_current_handoff(database, suffix="beta")

    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentRevisionHandoffBindingBlocked) as crossed,
    ):
        bind_staged_content_revision_handoff(
            session,
            course_id=second["course_id"],
            content_version_id=first["candidate_id"],
            review_key=first["review_key"],
            operator_user_id=first["author_id"],
        )
    assert {item.code for item in crossed.value.blockers} == {
        "revision_handoff_review_not_found"
    }

    unready = _seed_current_handoff(database, suffix="unready")
    with database.session_factory.begin() as session:
        candidate = session.get(ContentVersion, unready["candidate_id"])
        assert candidate is not None
        candidate.validation_status = "blocked"
        with pytest.raises(ContentRevisionHandoffBindingBlocked) as not_ready:
            bind_staged_content_revision_handoff(
                session,
                course_id=unready["course_id"],
                content_version_id=unready["candidate_id"],
                review_key=unready["review_key"],
                operator_user_id=unready["author_id"],
            )
    assert {item.code for item in not_ready.value.blockers} == {
        "revision_handoff_candidate_not_ready"
    }

    unchanged = _seed_current_handoff(database, suffix="clone")
    with database.session_factory.begin() as session:
        with pytest.raises(ContentRevisionHandoffBindingBlocked) as same_version:
            bind_staged_content_revision_handoff(
                session,
                course_id=unchanged["course_id"],
                content_version_id=unchanged["base_id"],
                review_key=unchanged["review_key"],
                operator_user_id=unchanged["author_id"],
            )
        candidate = session.get(ContentVersion, unchanged["candidate_id"])
        base = session.get(ContentVersion, unchanged["base_id"])
        assert candidate is not None and base is not None
        candidate.materialization_sha256 = base.materialization_sha256
        with pytest.raises(ContentRevisionHandoffBindingBlocked) as same_digest:
            bind_staged_content_revision_handoff(
                session,
                course_id=unchanged["course_id"],
                content_version_id=unchanged["candidate_id"],
                review_key=unchanged["review_key"],
                operator_user_id=unchanged["author_id"],
            )
    assert {item.code for item in same_version.value.blockers} == {
        "revision_handoff_candidate_same_as_base"
    }
    assert {item.code for item in same_digest.value.blockers} == {
        "revision_handoff_candidate_unchanged"
    }

    unauthorized = _seed_current_handoff(database, suffix="noauth")
    with database.session_factory.begin() as session:
        stranger = User(display_name="无权操作者")
        session.add(stranger)
        session.flush()
        with pytest.raises(ContentRevisionHandoffBindingBlocked) as missing_role:
            bind_staged_content_revision_handoff(
                session,
                course_id=unauthorized["course_id"],
                content_version_id=unauthorized["candidate_id"],
                review_key=unauthorized["review_key"],
                operator_user_id=stranger.id,
            )
    assert {item.code for item in missing_role.value.blockers} == {
        "revision_handoff_operator_unauthorized"
    }


def test_stage_cli_handoff_flags_are_all_or_nothing() -> None:
    parser = build_parser()
    omitted = parser.parse_args(
        [
            "stage",
            "--workbook",
            "/tmp/workbook.xlsx",
            "--assets",
            "/tmp/assets",
            "--label",
            "v2.0-draft",
        ]
    )
    assert revision_handoff_cli_binding(omitted) is None

    complete = parser.parse_args(
        [
            "stage",
            "--workbook",
            "/tmp/workbook.xlsx",
            "--assets",
            "/tmp/assets",
            "--label",
            "v2.0-draft",
            "--course-id",
            "course-id",
            "--revision-review-key",
            "review-key",
            "--operator-user-id",
            "operator-id",
        ]
    )
    assert revision_handoff_cli_binding(complete) == (
        "course-id",
        "review-key",
        "operator-id",
    )

    partial = parser.parse_args(
        [
            "stage",
            "--workbook",
            "/tmp/workbook.xlsx",
            "--assets",
            "/tmp/assets",
            "--label",
            "v2.0-draft",
            "--course-id",
            "course-id",
        ]
    )
    with pytest.raises(ContentRevisionHandoffBindingBlocked) as blocked:
        revision_handoff_cli_binding(partial)
    assert {item.code for item in blocked.value.blockers} == {
        "revision_handoff_cli_incomplete"
    }


def test_bound_candidate_cannot_publish_after_disposition_or_pointer_drift(
    database: Database,
    tmp_path: Path,
) -> None:
    seeded = _seed_current_handoff(database, suffix="publish-bound")
    now = datetime.now(UTC)

    with database.session_factory.begin() as session:
        bind_staged_content_revision_handoff(
            session,
            course_id=seeded["course_id"],
            content_version_id=seeded["candidate_id"],
            review_key=seeded["review_key"],
            operator_user_id=seeded["author_id"],
        )
        publisher = User(external_subject="operator:handoff-publish", status="active")
        admin = session.scalar(select(Role).where(Role.code == "admin"))
        if admin is None:
            admin = Role(code="admin", name="管理员")
            session.add(admin)
            session.flush()
        session.add(publisher)
        session.flush()
        session.add(
            UserRole(
                user_id=publisher.id,
                role_id=admin.id,
                scope_type="system",
                scope_id=None,
            )
        )
        _approve_candidate_for_publish(
            session,
            seeded["candidate_id"],
            publisher_id=publisher.id,
        )
        candidate = session.get(ContentVersion, seeded["candidate_id"])
        assert candidate is not None
        payload = _authorization_payload(
            candidate,
            now=now,
            evidence_dir=tmp_path / "bound" / "evidence",
            course_id=seeded["course_id"],
        )
        publisher_id = publisher.id

    authorization = tmp_path / "bound" / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    other = _seed_current_handoff(database, suffix="other-course")
    with database.session_factory() as session:
        candidate = session.get(ContentVersion, seeded["candidate_id"])
        assert candidate is not None
        other_payload = _authorization_payload(
            candidate,
            now=now,
            evidence_dir=tmp_path / "other" / "evidence",
            course_id=other["course_id"],
        )
    other_authorization = tmp_path / "other" / "release.json"
    other_authorization.write_text(json.dumps(other_payload), encoding="utf-8")
    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentReleaseBlocked) as crossed,
    ):
        publish_content_version(
            session,
            seeded["candidate_id"],
            publisher_id,
            course_id=other["course_id"],
            authorization_path=other_authorization,
            now=now,
        )
    assert "revision_handoff_course_unbound" in {
        item.code for item in crossed.value.blockers
    }

    with database.session_factory.begin() as session:
        original = session.get(
            MasteryInheritanceReviewDisposition,
            seeded["disposition_id"],
        )
        assert original is not None
        session.add(
            MasteryInheritanceReviewDisposition(
                review_id=original.review_id,
                course_id=seeded["course_id"],
                course_path_binding_id=original.course_path_binding_id,
                client_event_id="content-revision-after-bind",
                action="none",
                supersedes_disposition_id=original.id,
                decided_by_user_id=seeded["author_id"],
            )
        )
        session.flush()
        with pytest.raises(ContentReleaseBlocked) as superseded:
            publish_content_version(
                session,
                seeded["candidate_id"],
                publisher_id,
                course_id=seeded["course_id"],
                authorization_path=authorization,
                now=now,
            )
    assert "revision_handoff_disposition_not_current" in {
        item.code for item in superseded.value.blockers
    }

    restored = _seed_current_handoff(database, suffix="pointer-drift")
    with database.session_factory.begin() as session:
        bind_staged_content_revision_handoff(
            session,
            course_id=restored["course_id"],
            content_version_id=restored["candidate_id"],
            review_key=restored["review_key"],
            operator_user_id=restored["author_id"],
        )
        publisher = User(external_subject="operator:handoff-drift", status="active")
        admin = session.scalar(select(Role).where(Role.code == "admin"))
        assert admin is not None
        session.add(publisher)
        session.flush()
        session.add(
            UserRole(
                user_id=publisher.id,
                role_id=admin.id,
                scope_type="system",
                scope_id=None,
            )
        )
        _approve_candidate_for_publish(
            session,
            restored["candidate_id"],
            publisher_id=publisher.id,
        )
        course = session.get(Course, restored["course_id"])
        assert course is not None
        course.current_content_version_id = None
        candidate = session.get(ContentVersion, restored["candidate_id"])
        assert candidate is not None
        drift_payload = _authorization_payload(
            candidate,
            now=now,
            evidence_dir=tmp_path / "drift" / "evidence",
            course_id=restored["course_id"],
        )
        publisher_id = publisher.id
    drift_authorization = tmp_path / "drift" / "release.json"
    drift_authorization.write_text(json.dumps(drift_payload), encoding="utf-8")
    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentReleaseBlocked) as drifted,
    ):
        publish_content_version(
            session,
            restored["candidate_id"],
            publisher_id,
            course_id=restored["course_id"],
            authorization_path=drift_authorization,
            now=now,
        )
    assert "revision_handoff_generation_not_current" in {
        item.code for item in drifted.value.blockers
    }


def test_unbound_candidate_keeps_generic_publish_contract(
    database: Database,
    tmp_path: Path,
) -> None:
    seeded = _seed_current_handoff(database, suffix="unbound-publish")
    now = datetime.now(UTC)

    with database.session_factory.begin() as session:
        publisher = User(external_subject="operator:generic-publish", status="active")
        admin = Role(code="admin", name="管理员")
        session.add_all([publisher, admin])
        session.flush()
        session.add(
            UserRole(
                user_id=publisher.id,
                role_id=admin.id,
                scope_type="system",
                scope_id=None,
            )
        )
        _approve_candidate_for_publish(
            session,
            seeded["candidate_id"],
            publisher_id=publisher.id,
        )
        candidate = session.get(ContentVersion, seeded["candidate_id"])
        assert candidate is not None
        payload = _authorization_payload(
            candidate,
            now=now,
            evidence_dir=tmp_path / "evidence",
            course_id=seeded["course_id"],
        )
        publisher_id = publisher.id

    authorization = tmp_path / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with database.session_factory.begin() as session:
        published = publish_content_version(
            session,
            seeded["candidate_id"],
            publisher_id,
            course_id=seeded["course_id"],
            authorization_path=authorization,
            now=now,
        )
        course = session.get(Course, seeded["course_id"])
        bindings = session.scalar(
            select(func.count()).select_from(ContentRevisionHandoffBinding)
        )
        consumptions = session.scalar(
            select(func.count()).select_from(ContentRevisionHandoffConsumption)
        )

    assert published.status == "published"
    assert course is not None
    assert course.current_content_version_id == seeded["candidate_id"]
    assert bindings == 0
    assert consumptions == 0


def _publish_bound_candidate(
    database: Database,
    seeded: dict[str, str],
    now: datetime,
    tmp_path: Path,
    *,
    suffix: str,
) -> tuple[ContentVersion, str, Path]:
    with database.session_factory.begin() as session:
        bind_staged_content_revision_handoff(
            session,
            course_id=seeded["course_id"],
            content_version_id=seeded["candidate_id"],
            review_key=seeded["review_key"],
            operator_user_id=seeded["author_id"],
        )
        publisher = User(
            external_subject=f"operator:handoff-consume-{suffix}",
            status="active",
        )
        admin = session.scalar(select(Role).where(Role.code == "admin"))
        if admin is None:
            admin = Role(code="admin", name="管理员")
            session.add(admin)
            session.flush()
        session.add(publisher)
        session.flush()
        session.add(
            UserRole(
                user_id=publisher.id,
                role_id=admin.id,
                scope_type="system",
                scope_id=None,
            )
        )
        _approve_candidate_for_publish(
            session,
            seeded["candidate_id"],
            publisher_id=publisher.id,
        )
        candidate = session.get(ContentVersion, seeded["candidate_id"])
        assert candidate is not None
        payload = _authorization_payload(
            candidate,
            now=now,
            evidence_dir=tmp_path / suffix / "evidence",
            course_id=seeded["course_id"],
        )
        publisher_id = publisher.id

    authorization = tmp_path / suffix / "release.json"
    authorization.write_text(json.dumps(payload), encoding="utf-8")

    with database.session_factory.begin() as session:
        published = publish_content_version(
            session,
            seeded["candidate_id"],
            publisher_id,
            course_id=seeded["course_id"],
            authorization_path=authorization,
            now=now,
        )
        return published, publisher_id, authorization


def test_bound_candidate_publish_consumes_handoff_binding(
    database: Database,
    tmp_path: Path,
) -> None:
    seeded = _seed_current_handoff(database, suffix="consume-one")
    now = datetime.now(UTC)

    published, publisher_id, _authorization = _publish_bound_candidate(
        database,
        seeded,
        now,
        tmp_path,
        suffix="consume-one",
    )

    with database.session_factory() as session:
        consumption = session.scalar(select(ContentRevisionHandoffConsumption))
        release_consumption = session.scalar(select(ReleaseConsumption))
        binding = session.scalar(select(ContentRevisionHandoffBinding))
        audit_count = session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "content.revision_handoff_consumed")
        )
        course = session.get(Course, seeded["course_id"])
        candidate = session.get(ContentVersion, seeded["candidate_id"])

    assert published.status == "published"
    assert course is not None
    assert course.current_content_version_id == seeded["candidate_id"]
    assert consumption is not None
    assert binding is not None
    assert consumption.binding_id == binding.id
    assert consumption.course_id == seeded["course_id"]
    assert consumption.content_version_id == seeded["candidate_id"]
    assert release_consumption is not None
    assert consumption.release_consumption_id == release_consumption.id
    assert consumption.consumed_by_user_id == publisher_id
    assert audit_count == 1
    assert candidate is not None and candidate.status == "published"


def test_bound_handoff_binding_single_consumption_is_enforced(
    database: Database,
) -> None:
    seeded = _seed_current_handoff(database, suffix="consume-once")

    with database.session_factory.begin() as session:
        binding_result = bind_staged_content_revision_handoff(
            session,
            course_id=seeded["course_id"],
            content_version_id=seeded["candidate_id"],
            review_key=seeded["review_key"],
            operator_user_id=seeded["author_id"],
        )
        first = consume_content_revision_handoffs_for_publish(
            session,
            content_version_id=seeded["candidate_id"],
            course_id=seeded["course_id"],
            release_consumption_id="release-consume-once",
            consumed_by_user_id=seeded["author_id"],
        )
        session.flush()

        with pytest.raises(
            ContentRevisionHandoffConsumptionBlocked
        ) as replayed:
            consume_content_revision_handoffs_for_publish(
                session,
                content_version_id=seeded["candidate_id"],
                course_id=seeded["course_id"],
                release_consumption_id="release-consume-once",
                consumed_by_user_id=seeded["author_id"],
            )
        session.flush()

        consumption = session.scalar(select(ContentRevisionHandoffConsumption))
        audit_count = session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.action == "content.revision_handoff_consumed")
        )

    assert len(first) == 1
    assert consumption is not None
    assert consumption.binding_id == binding_result.binding_id
    assert consumption.release_consumption_id == "release-consume-once"
    assert audit_count == 1
    assert "revision_handoff_already_consumed" in {
        item.code for item in replayed.value.blockers
    }
