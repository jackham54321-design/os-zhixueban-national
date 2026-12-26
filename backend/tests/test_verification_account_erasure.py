from datetime import timedelta

import pytest
from sqlalchemy import select, update

from os_agent_system.core.database import Base, Database
from os_agent_system.core.types import utc_now
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import Course, Role, User
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.identity.deletion import build_deletion_plan, mark_deletion_completed
from os_agent_system.modules.identity.models import EmailVerificationCode
from os_agent_system.modules.identity.schemas import GrantRoleRequest
from os_agent_system.modules.pilot.models import DataDeletionRequest, subject_tombstone_sha256


def test_verification_records_bind_and_cascade_with_account(tmp_path):
    database = Database(f"sqlite+pysqlite:///{tmp_path / 'erasure.db'}")
    Base.metadata.create_all(database.engine)
    email = "erasure@example.invalid"
    with database.session_factory.begin() as session:
        session.add_all([Course(code="OS", title="OS"), Role(code="student", name="Student")])
        session.flush()
        api = IdentityDatabaseApi(session)
        _, old_id = api.prepare_registration_code(
            email=email, code_digest="a" * 64, ttl_minutes=15, request_id="old-register"
        )
        api.finalize_registration_code_delivery(
            code_id=old_id, delivery_status="sent", request_id="old-delivery"
        )
        _, current_id = api.prepare_registration_code(
            email=email, code_digest="b" * 64, ttl_minutes=15, request_id="register"
        )
        api.finalize_registration_code_delivery(
            code_id=current_id, delivery_status="sent", request_id="delivery"
        )
        result = api.register_student(
            email=email,
            code_digest="b" * 64,
            password_hash="synthetic-hash",
            course_code="OS",
            token_digest="c" * 64,
            token_ttl_hours=1,
            request_id="student",
        )
        assert result["result_code"] == "ok"
        user_id = result["user_id"]
        api.prepare_password_reset_code(
            email=email, code_digest="d" * 64, ttl_minutes=15, request_id="reset"
        )
        codes = list(session.scalars(select(EmailVerificationCode)))
        assert len(codes) == 3
        assert all(code.user_id == user_id for code in codes)
        codes[0].expires_at = utc_now() - timedelta(days=1)
        request = DataDeletionRequest(
            user_id=user_id, subject_tombstone_sha256=subject_tombstone_sha256(user_id)
        )
        session.add(request)
        session.flush()
        request_id = request.id
        plan = build_deletion_plan(session, request_id)
        assert plan["cascade_rows"]["email_verification_codes"] == 3
        assert email not in str(plan)
        session.delete(session.get(User, user_id))
    evidence = tmp_path / "manual-erasure.json"
    evidence.write_text('{"synthetic":true}')
    evidence.chmod(0o600)
    with database.session_factory.begin() as session:
        assert session.scalar(select(EmailVerificationCode.id)) is None
        with pytest.raises(ValueError, match="participant data remains"):
            mark_deletion_completed(session, request_id, evidence_path=evidence)
        session.execute(
            update(AuditEvent).where(AuditEvent.resource_id == user_id).values(resource_id=None)
        )
        result = mark_deletion_completed(session, request_id, evidence_path=evidence)
        assert result.status == "completed"
        assert result.user_id != user_id


def test_admin_role_contract_rejects_student():
    with pytest.raises(ValueError):
        GrantRoleRequest(email="student@example.invalid", role="student")
