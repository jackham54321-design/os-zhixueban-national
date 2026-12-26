from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from Crypto.PublicKey import ECC
from sqlalchemy import select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentReviewQaAuthorization,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    User,
)
from os_agent_system.modules.content.review_qa import (
    ReviewQaDeltaDenied,
    assert_review_qa_delta_allowed,
    configure_review_qa_delta_guard,
)
from os_agent_system.modules.learning.models import LearningPath
from os_agent_system.modules.release.signing import sign_release_authorization_payload


def _configure_signed_ledger(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    user_id: str,
    course_id: str,
    binding_id: str,
    version_id: str,
    allowed_tables: dict[str, int],
    allowed_event_types: list[str],
) -> str:
    private_key = ECC.generate(curve="Ed25519")
    trust = tmp_path / "review-qa-trust.json"
    trust.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "source": "os-agent-release-approval-trust",
                "algorithm": "ed25519",
                "key_id": "review-qa-test-key",
                "approver_id": "owner-test",
                "public_key_pem": private_key.public_key().export_key(format="PEM"),
            }
        ),
        encoding="utf-8",
    )
    trust.chmod(0o600)
    now = datetime.now(UTC)
    payload: dict[str, object] = {
        "schema_version": 1,
        "source": "os-agent-content-review-qa-ledger",
        "run_id": "review-qa-test-run",
        "user_id": user_id,
        "course_id": course_id,
        "course_path_binding_id": binding_id,
        "content_version_id": version_id,
        "issued_at": (now - timedelta(minutes=1)).isoformat(),
        "expires_at": (now + timedelta(minutes=10)).isoformat(),
        "allowed_tables": allowed_tables,
        "allowed_event_types": allowed_event_types,
        "authorization": {"approved_by": "owner-test"},
    }
    signed = sign_release_authorization_payload(
        payload,
        private_key=private_key,
        key_id="review-qa-test-key",
    )
    ledger = tmp_path / "review-qa-ledger.json"
    ledger.write_text(
        json.dumps(signed, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
        encoding="utf-8",
    )
    ledger.chmod(0o600)
    monkeypatch.setenv("OS_AGENT_RELEASE_APPROVAL_TRUST_FILE", str(trust))
    monkeypatch.setenv("OS_AGENT_CONTENT_REVIEW_QA_LEDGER_FILE", str(ledger))
    return hashlib.sha256(ledger.read_bytes()).hexdigest()


def _bind_test_qa_ledger(
    database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    authorization_id: str,
    allowed_tables: dict[str, int],
    allowed_event_types: list[str],
) -> None:
    with database.session_factory.begin() as session:
        authorization = session.get(ContentReviewQaAuthorization, authorization_id)
        assert authorization is not None
        authorization.intended_delta_sha256 = _configure_signed_ledger(
            tmp_path,
            monkeypatch,
            user_id=authorization.user_id,
            course_id=authorization.course_id,
            binding_id=authorization.course_path_binding_id,
            version_id=authorization.content_version_id,
            allowed_tables=allowed_tables,
            allowed_event_types=allowed_event_types,
        )


def test_signed_review_qa_ledger_enforces_database_write_cap(
    database: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with database.session_factory.begin() as session:
        user = User(external_subject="review-qa:student")
        course = Course(code="REVIEW-QA", title="Review QA")
        version = ContentVersion(
            label="review-qa-draft",
            workbook_sha256="a" * 64,
            assets_sha256="b" * 64,
            source_workbook="/fixture/review-qa.xlsx",
            source_assets="/fixture/review-qa-assets",
            status="staging",
            validation_status="ready",
            teacher_approved=False,
        )
        session.add_all([user, course, version])
        session.flush()
        binding = CoursePathContentBinding(
            course_id=course.id,
            path_type="course_current",
            content_version_id=version.id,
            status="draft",
        )
        session.add(binding)
        session.flush()
        digest = _configure_signed_ledger(
            tmp_path,
            monkeypatch,
            user_id=user.id,
            course_id=course.id,
            binding_id=binding.id,
            version_id=version.id,
            allowed_tables={"stage_attempts": 2, "learning_paths": 1},
            allowed_event_types=["stage_assembled", "position_updated"],
        )
        authorization = ContentReviewQaAuthorization(
            user_id=user.id,
            course_id=course.id,
            course_path_binding_id=binding.id,
            content_version_id=version.id,
            intended_delta_sha256=digest,
            expires_at=datetime.now(UTC) + timedelta(minutes=15),
            status="active",
        )
        session.add(authorization)
        session.flush()
        identity = (user.id, course.id, binding.id, version.id, authorization.id)

    for _ in range(2):
        with database.session_factory.begin() as session:
            assert_review_qa_delta_allowed(
                session,
                user_id=identity[0],
                course_id=identity[1],
                course_path_binding_id=identity[2],
                content_version_id=identity[3],
                table_name="stage_attempts",
                event_type="stage_assembled",
            )

    with (
        database.session_factory.begin() as session,
        pytest.raises(ReviewQaDeltaDenied, match="review_qa_delta_limit_reached"),
    ):
        assert_review_qa_delta_allowed(
            session,
            user_id=identity[0],
            course_id=identity[1],
            course_path_binding_id=identity[2],
            content_version_id=identity[3],
            table_name="stage_attempts",
            event_type="stage_assembled",
        )
    with database.session_factory() as session:
        authorization = session.scalar(
            select(ContentReviewQaAuthorization).where(
                ContentReviewQaAuthorization.id == identity[4]
            )
        )
        assert authorization is not None
        assert authorization.usage_counters == {"stage_attempts": 2}

    with database.session_factory.begin() as session:
        configure_review_qa_delta_guard(
            session,
            user_id=identity[0],
            course_id=identity[1],
            course_path_binding_id=identity[2],
            content_version_id=identity[3],
            event_type="position_updated",
        )
        path = LearningPath(
            user_id=identity[0],
            course_id=identity[1],
            content_version_id=identity[3],
            course_path_binding_id=identity[2],
            path_type="beginner",
        )
        session.add(path)
        session.flush()
        path.target = "stable-row-key"
        session.flush()
        authorization = session.get(ContentReviewQaAuthorization, identity[4])
        assert authorization is not None
        assert authorization.usage_counters == {
            "stage_attempts": 2,
            "learning_paths": 1,
        }
