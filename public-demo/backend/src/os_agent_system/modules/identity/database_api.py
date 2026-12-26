"""Typed adapter for the narrow PostgreSQL identity function surface.

Production PostgreSQL sessions never mutate identity tables directly.  The
SQLite branch is a deterministic local/test implementation of the same result
codes so existing offline fixtures do not need PostgreSQL privileges.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Any

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from os_agent_system.core.types import new_id, utc_now
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import (
    Course,
    Enrollment,
    Role,
    TeacherProgressCohortGrant,
    User,
    UserRole,
)
from os_agent_system.modules.identity.models import (
    AccessToken,
    EmailVerificationCode,
    StudentRosterEntry,
)
from os_agent_system.modules.pilot.models import (
    DataDeletionRequest,
    PilotConsentEvent,
)


def _as_utc(value: Any) -> Any:
    if getattr(value, "tzinfo", None) is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True)
class AuthenticatedIdentity:
    user_id: str
    access_token_id: str
    email: str
    assignments: tuple[dict[str, Any], ...]
    expires_at: Any


class _RosterRegistrationRejected(Exception):
    pass


class IdentityDatabaseApi:
    def __init__(self, session: Session) -> None:
        self.session = session

    @property
    def is_postgresql(self) -> bool:
        return bool(
            self.session.bind is not None
            and self.session.bind.dialect.name == "postgresql"
        )

    def student_roster_course_active(self, *, course_id: str) -> bool:
        if self.is_postgresql:
            return bool(self.session.scalar(
                text("SELECT identity_api.student_roster_course_active(:course_id)"),
                {"course_id": course_id},
            ))
        return bool(self.session.scalar(select(Course.id).where(
            Course.id == course_id, Course.status == "active",
        )))

    def student_roster_bound(
        self, *, user_id: str, access_token_id: str, course_id: str,
    ) -> bool:
        if self.is_postgresql:
            return bool(self.session.scalar(
                text("SELECT identity_api.student_roster_bound(:token_id, :user_id, :course_id)"),
                {"token_id": access_token_id, "user_id": user_id, "course_id": course_id},
            ))
        return bool(self.session.scalar(
            select(StudentRosterEntry.id)
            .join(Enrollment, (Enrollment.user_id == StudentRosterEntry.bound_user_id)
                  & (Enrollment.course_id == StudentRosterEntry.course_id))
            .where(StudentRosterEntry.bound_user_id == user_id, Enrollment.status == "active",
                   StudentRosterEntry.course_id == course_id)
            .limit(1)
        ))

    def bind_student_roster(
        self, *, user_id: str, access_token_id: str, course_id: str, student_number: str,
        full_name: str, consent_version: str, policy_sha256: str,
    ) -> str:
        if self.is_postgresql:
            return str(self.session.scalar(
                text("SELECT identity_api.bind_student_roster("
                     ":token_id, :user_id, :course_id, :number, :name, :version, :sha)"),
                {"token_id": access_token_id, "user_id": user_id, "course_id": course_id,
                 "number": student_number,
                 "name": full_name, "version": consent_version, "sha": policy_sha256},
            ))
        if not self.lock_and_validate_token_subject(
            access_token_id=access_token_id, user_id=user_id
        ):
            return "unavailable"
        allowed = self.session.scalar(
            select(UserRole.id).join(Role, Role.id == UserRole.role_id).where(
                UserRole.user_id == user_id, Role.code == "student",
                ((UserRole.scope_type == "system") & UserRole.scope_id.is_(None))
                | ((UserRole.scope_type == "course") & (UserRole.scope_id == course_id)),
            ).limit(1)
        )
        if not allowed:
            return "not_matched"
        consent = self.session.scalar(
            select(PilotConsentEvent).where(PilotConsentEvent.user_id == user_id)
            .order_by(PilotConsentEvent.occurred_at.desc(), PilotConsentEvent.id.desc()).limit(1)
        )
        deleting = self.session.scalar(
            select(DataDeletionRequest.id).where(
                DataDeletionRequest.user_id == user_id,
                DataDeletionRequest.status.in_(("pending", "in_progress")),
            ).limit(1)
        )
        if (deleting or consent is None or consent.decision != "granted"
                or consent.consent_version != consent_version
                or consent.policy_sha256 != policy_sha256):
            return "consent_required"
        roster = list(self.session.scalars(
            select(StudentRosterEntry)
            .join(Enrollment, Enrollment.course_id == StudentRosterEntry.course_id)
            .where(
                Enrollment.user_id == user_id, Enrollment.status == "active",
                StudentRosterEntry.course_id == course_id,
                StudentRosterEntry.student_number == student_number,
                StudentRosterEntry.full_name == full_name,
            ).order_by(StudentRosterEntry.course_id).with_for_update()
        ))
        if not roster or any(item.bound_user_id not in (None, user_id) for item in roster):
            return "not_matched"
        try:
            with self.session.begin_nested():
                for item in roster:
                    if item.bound_user_id == user_id:
                        continue
                    changed = self.session.execute(
                        update(StudentRosterEntry).where(
                            StudentRosterEntry.id == item.id,
                            StudentRosterEntry.bound_user_id.is_(None),
                        ).values(bound_user_id=user_id)
                    ).rowcount
                    if not changed:
                        raise _RosterRegistrationRejected
        except IntegrityError:
            return "not_matched"
        except _RosterRegistrationRejected:
            return "not_matched"
        return "ok"

    def register_student_matched(
        self, *, course_id: str, student_number: str, full_name: str, consent_version: str,
        policy_sha256: str, **registration: Any,
    ) -> dict[str, Any]:
        if self.is_postgresql:
            row = self.session.execute(
                text("SELECT * FROM identity_api.register_student_matched("
                     ":email,:code_digest,:password_hash,:course_code,:token_digest,"
                     "CAST(:token_ttl_hours AS smallint),:request_id,:student_number,"
                     ":full_name,:consent_version,:policy_sha256,:course_id)"),
                {**registration, "course_id": course_id,
                 "student_number": student_number, "full_name": full_name,
                 "consent_version": consent_version, "policy_sha256": policy_sha256},
            ).mappings().one()
            return dict(row)
        try:
            with self.session.begin_nested():
                course = self.session.scalar(select(Course).where(
                    Course.id == course_id, Course.status == "active",
                ))
                if course is None:
                    return {"result_code": "course_unavailable"}
                result = self.register_student(**{**registration, "course_code": course.code})
                if result.get("result_code") != "ok":
                    return result
                if result.get("course_id") != course_id:
                    raise _RosterRegistrationRejected
                self.session.add(PilotConsentEvent(
                    user_id=result["user_id"], consent_version=consent_version,
                    policy_sha256=policy_sha256, decision="granted", recorded_via="registration",
                ))
                self.session.flush()
                bound = self.bind_student_roster(
                    user_id=result["user_id"], access_token_id=result["token_id"],
                    course_id=course_id,
                    student_number=student_number, full_name=full_name,
                    consent_version=consent_version, policy_sha256=policy_sha256,
                )
                if bound != "ok":
                    raise _RosterRegistrationRejected
                return result
        except _RosterRegistrationRejected:
            return {"result_code": "student_roster_not_matched"}

    def teacher_roster_identities(
        self, *, user_id: str, access_token_id: str, course_id: str,
        student_ids: list[str], cohort_code: str,
    ) -> dict[str, tuple[str | None, str | None]]:
        if not student_ids:
            return {}
        if self.is_postgresql:
            rows = self.session.execute(
                text(
                    "SELECT * FROM identity_api.teacher_cohort_roster_identities("
                    ":token_id, :user_id, :course_id, :cohort_code, :student_ids)"
                ),
                {"token_id": access_token_id, "user_id": user_id, "course_id": course_id,
                 "student_ids": student_ids,
                 "cohort_code": cohort_code},
            ).all()
        else:
            teacher_token = (
                select(AccessToken.id)
                .join(User, User.id == AccessToken.user_id)
                .join(UserRole, UserRole.user_id == User.id)
                .join(Role, Role.id == UserRole.role_id)
                .where(
                    AccessToken.id == access_token_id, AccessToken.user_id == user_id,
                    AccessToken.status == "active", AccessToken.revoked_at.is_(None),
                    AccessToken.expires_at > utc_now(), User.status == "active",
                    User.deleted_at.is_(None), Role.code == "teacher",
                    or_(and_(UserRole.scope_type == "system", UserRole.scope_id.is_(None)),
                        and_(UserRole.scope_type == "course", UserRole.scope_id == course_id)),
                ).correlate(None).exists()
            )
            current_consent = (
                select(PilotConsentEvent.id)
                .where(PilotConsentEvent.user_id == Enrollment.user_id)
                .order_by(PilotConsentEvent.occurred_at.desc(), PilotConsentEvent.id.desc())
                .limit(1).correlate(Enrollment).scalar_subquery()
            )
            student_role = select(UserRole.id).join(Role, Role.id == UserRole.role_id).where(
                UserRole.user_id == Enrollment.user_id, Role.code == "student",
                or_(and_(UserRole.scope_type == "system", UserRole.scope_id.is_(None)),
                    and_(UserRole.scope_type == "course", UserRole.scope_id == course_id)),
            ).exists()
            query = select(Enrollment.user_id, StudentRosterEntry.student_number,
                           StudentRosterEntry.full_name).select_from(Enrollment).join(
                User, User.id == Enrollment.user_id,
            ).outerjoin(
                StudentRosterEntry, and_(
                    StudentRosterEntry.bound_user_id == Enrollment.user_id,
                    StudentRosterEntry.course_id == Enrollment.course_id,
                ),
            ).where(
                Enrollment.course_id == course_id,
                Enrollment.user_id.in_(student_ids),
                Enrollment.status == "active", Enrollment.cohort_code == cohort_code,
                User.status == "active", User.deleted_at.is_(None), student_role, teacher_token,
                ~select(PilotConsentEvent.id).where(
                    PilotConsentEvent.id == current_consent,
                    PilotConsentEvent.decision == "withdrawn",
                ).correlate(Enrollment).exists(),
                ~select(DataDeletionRequest.id).where(
                    DataDeletionRequest.user_id == Enrollment.user_id,
                    DataDeletionRequest.status.in_(("pending", "in_progress")),
                ).exists(),
                select(TeacherProgressCohortGrant.teacher_id).where(
                    TeacherProgressCohortGrant.teacher_id == user_id,
                    TeacherProgressCohortGrant.course_id == course_id,
                    TeacherProgressCohortGrant.cohort_code == cohort_code,
                ).exists(),
            )
            rows = self.session.execute(query).all()
        return {str(user): (number, name) for user, number, name in rows}

    def hit_auth_rate_limit(
        self,
        *,
        subject_digest: str,
        scope: str,
        limit_per_minute: int,
    ) -> tuple[bool, int, int]:
        if not self.is_postgresql:
            raise RuntimeError("SQLite rate limiting uses the local counter")
        row = self.session.execute(
            text(
                "SELECT * FROM identity_api.hit_auth_rate_limit("
                ":subject_digest,:scope,CAST(:limit_per_minute AS smallint))"
            ),
            {
                "subject_digest": subject_digest,
                "scope": scope,
                "limit_per_minute": limit_per_minute,
            },
        ).one()
        return bool(row.allowed), int(row.request_count), int(row.retry_after_seconds)

    def prepare_registration_code(
        self,
        *,
        email: str,
        code_digest: str,
        ttl_minutes: int,
        request_id: str,
    ) -> tuple[str, str | None]:
        if self.is_postgresql:
            result_row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.prepare_registration_code("
                    ":email,:code_digest,CAST(:ttl_minutes AS smallint),:request_id)"
                ),
                {
                    "email": email,
                    "code_digest": code_digest,
                    "ttl_minutes": ttl_minutes,
                    "request_id": request_id,
                },
            ).one()
            return str(result_row.result_code), result_row.code_id

        if self.session.scalar(select(User.id).where(User.email == email)) is not None:
            return "no_change", None
        now = utc_now()
        for verification in self.session.scalars(
            select(EmailVerificationCode).where(
                EmailVerificationCode.email == email,
                EmailVerificationCode.purpose == "register",
                EmailVerificationCode.used_at.is_(None),
            )
        ):
            verification.used_at = now
            verification.delivery_status = "failed"
        code_id = new_id()
        self.session.add(
            EmailVerificationCode(
                id=code_id,
                email=email,
                purpose="register",
                code_digest=code_digest,
                expires_at=(now + timedelta(minutes=ttl_minutes)).astimezone(UTC),
                delivery_status="pending",
            )
        )
        self.session.flush()
        return "ok", code_id

    def prepare_password_reset_code(
        self,
        *,
        email: str,
        code_digest: str,
        ttl_minutes: int,
        request_id: str,
    ) -> tuple[str, str | None]:
        if self.is_postgresql:
            result_row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.prepare_password_reset_code("
                    ":email,:code_digest,CAST(:ttl_minutes AS smallint),:request_id)"
                ),
                {"email": email, "code_digest": code_digest,
                 "ttl_minutes": ttl_minutes, "request_id": request_id},
            ).one()
            return str(result_row.result_code), result_row.code_id
        user = self.session.scalar(select(User).where(
            User.email == email, User.status == "active", User.deleted_at.is_(None),
            User.password_hash.is_not(None),
        ))
        if user is None:
            return "no_change", None
        now = utc_now()
        for verification in self.session.scalars(select(EmailVerificationCode).where(
            EmailVerificationCode.email == email,
            EmailVerificationCode.purpose == "password_reset",
            EmailVerificationCode.used_at.is_(None),
        )):
            verification.used_at = now
            verification.delivery_status = "failed"
        code_id = new_id()
        self.session.add(EmailVerificationCode(
            id=code_id, user_id=user.id, email=email,
            purpose="password_reset", code_digest=code_digest,
            expires_at=(now + timedelta(minutes=ttl_minutes)).astimezone(UTC),
            delivery_status="pending",
        ))
        self.session.flush()
        return "ok", code_id

    def finalize_registration_code_delivery(
        self,
        *,
        code_id: str,
        delivery_status: str,
        request_id: str,
    ) -> str:
        if self.is_postgresql:
            result_row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.finalize_registration_code_delivery("
                    ":code_id,:delivery_status,:request_id)"
                ),
                {
                    "code_id": code_id,
                    "delivery_status": delivery_status,
                    "request_id": request_id,
                },
            ).one()
            return str(result_row.result_code)
        verification = self.session.get(EmailVerificationCode, code_id)
        if verification is None or verification.delivery_status != "pending":
            return "delivery_state_invalid"
        verification.delivery_status = delivery_status
        if delivery_status == "failed":
            verification.used_at = utc_now()
        self.session.flush()
        return "ok"

    def register_student(
        self,
        *,
        email: str,
        code_digest: str,
        password_hash: str,
        course_code: str,
        token_digest: str,
        token_ttl_hours: int,
        request_id: str,
    ) -> dict[str, Any]:
        if self.is_postgresql:
            row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.register_student("
                    ":email,:code_digest,:password_hash,:course_code,"
                    ":token_digest,CAST(:token_ttl_hours AS smallint),:request_id)"
                ),
                {
                    "email": email,
                    "code_digest": code_digest,
                    "password_hash": password_hash,
                    "course_code": course_code,
                    "token_digest": token_digest,
                    "token_ttl_hours": token_ttl_hours,
                    "request_id": request_id,
                },
            ).mappings().one()
            return dict(row)

        now = utc_now()
        code = self.session.scalar(
            select(EmailVerificationCode)
            .where(
                EmailVerificationCode.email == email,
                EmailVerificationCode.purpose == "register",
                EmailVerificationCode.delivery_status == "sent",
                EmailVerificationCode.used_at.is_(None),
            )
            .order_by(EmailVerificationCode.created_at.desc())
        )
        if (
            code is None
            or _as_utc(code.expires_at) <= now
            or code.code_digest != code_digest
        ):
            return {"result_code": "invalid_or_expired_code"}
        if self.session.scalar(select(User.id).where(User.email == email)) is not None:
            return {"result_code": "email_already_registered"}
        course = self.session.scalar(
            select(Course).where(Course.code == course_code, Course.status == "active")
        )
        if course is None:
            return {"result_code": "course_unavailable"}
        role = self.session.scalar(select(Role).where(Role.code == "student"))
        if role is None:
            raise RuntimeError("identity_student_role_missing")
        user = User(
            email=email,
            password_hash=password_hash,
            display_name=email.split("@", maxsplit=1)[0],
            status="active",
        )
        self.session.add(user)
        self.session.flush()
        for verification in self.session.scalars(
            select(EmailVerificationCode).where(EmailVerificationCode.email == email)
        ):
            verification.user_id = user.id
        self.session.add_all(
            [
                UserRole(
                    user_id=user.id,
                    role_id=role.id,
                    scope_type="course",
                    scope_id=course.id,
                ),
                Enrollment(user_id=user.id, course_id=course.id, status="active"),
            ]
        )
        expires_at = (now + timedelta(hours=token_ttl_hours)).astimezone(UTC)
        token = AccessToken(
            user_id=user.id,
            label="public-register",
            token_digest=token_digest,
            status="active",
            expires_at=expires_at,
        )
        self.session.add(token)
        code.used_at = now
        self.session.flush()
        self._audit(
            actor_user_id=user.id,
            action="identity.register",
            resource_type="user",
            resource_id=user.id,
            request_id=request_id,
            details={"course_id": course.id},
        )
        return {
            "result_code": "ok",
            "user_id": user.id,
            "course_id": course.id,
            "token_id": token.id,
            "expires_at": expires_at,
            "roles": ["student"],
        }

    def lookup_login(self, *, email: str) -> tuple[str, str | None, str | None]:
        if self.is_postgresql:
            row = self.session.execute(
                text("SELECT * FROM identity_api.lookup_login(:email)"),
                {"email": email},
            ).one()
            return str(row.result_code), row.user_id, row.password_hash
        user = self.session.scalar(
            select(User).where(
                User.email == email,
                User.status == "active",
                User.deleted_at.is_(None),
            )
        )
        if user is None or not user.password_hash:
            return "not_found", None, None
        return "ok", user.id, user.password_hash

    def issue_login_token(
        self,
        *,
        email: str,
        expected_password_hash: str,
        token_digest: str,
        token_ttl_hours: int,
        request_id: str,
    ) -> dict[str, Any]:
        if self.is_postgresql:
            row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.issue_login_token("
                    ":email,:expected_password_hash,:token_digest,"
                    "CAST(:token_ttl_hours AS smallint),:request_id)"
                ),
                {
                    "email": email,
                    "expected_password_hash": expected_password_hash,
                    "token_digest": token_digest,
                    "token_ttl_hours": token_ttl_hours,
                    "request_id": request_id,
                },
            ).mappings().one()
            return dict(row)
        user = self.session.scalar(
            select(User).where(
                User.email == email,
                User.status == "active",
                User.deleted_at.is_(None),
            )
        )
        if user is None or user.password_hash != expected_password_hash:
            return {"result_code": "invalid_credentials"}
        now = utc_now()
        expires_at = (now + timedelta(hours=token_ttl_hours)).astimezone(UTC)
        token = AccessToken(
            user_id=user.id,
            label="public-login",
            token_digest=token_digest,
            status="active",
            expires_at=expires_at,
        )
        self.session.add(token)
        self.session.flush()
        roles = list(
            self.session.scalars(
                select(Role.code)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == user.id)
                .distinct()
                .order_by(Role.code)
            )
        )
        self._audit(
            actor_user_id=user.id,
            action="identity.login",
            resource_type="user",
            resource_id=user.id,
            request_id=request_id,
            details={},
        )
        return {
            "result_code": "ok",
            "user_id": user.id,
            "token_id": token.id,
            "expires_at": expires_at,
            "roles": roles,
        }

    def authenticate_access_token(
        self,
        *,
        token_digest: str,
        touch: bool,
    ) -> AuthenticatedIdentity | None:
        if self.is_postgresql:
            row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.authenticate_access_token("
                    ":token_digest,:touch)"
                ),
                {"token_digest": token_digest, "touch": touch},
            ).mappings().one_or_none()
            if row is None:
                return None
            return AuthenticatedIdentity(
                user_id=str(row["user_id"]),
                access_token_id=str(row["access_token_id"]),
                email=str(row["email"]),
                assignments=tuple(row["assignments"] or ()),
                expires_at=row["expires_at"],
            )
        token = self.session.scalar(
            select(AccessToken).where(AccessToken.token_digest == token_digest)
        )
        now = utc_now()
        if (
            token is None
            or token.status != "active"
            or token.revoked_at is not None
            or _as_utc(token.expires_at) <= now
        ):
            return None
        user = self.session.get(User, token.user_id)
        if user is None or user.status != "active" or user.deleted_at is not None:
            return None
        assignments = tuple(
            {
                "code": code,
                "scope_type": scope_type,
                "scope_id": scope_id,
            }
            for code, scope_type, scope_id in self.session.execute(
                select(Role.code, UserRole.scope_type, UserRole.scope_id)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == user.id)
                .order_by(Role.code, UserRole.scope_type, UserRole.scope_id)
            ).tuples()
        )
        if touch:
            token.last_used_at = now
        return AuthenticatedIdentity(
            user_id=user.id,
            access_token_id=token.id,
            email=str(user.email or ""),
            assignments=assignments,
            expires_at=token.expires_at,
        )

    def lock_and_validate_token_subject(
        self,
        *,
        access_token_id: str,
        user_id: str,
    ) -> bool:
        if self.is_postgresql:
            return bool(
                self.session.execute(
                    text(
                        "SELECT valid FROM "
                        "identity_api.lock_and_validate_token_subject("
                        ":access_token_id,:user_id)"
                    ),
                    {"access_token_id": access_token_id, "user_id": user_id},
                ).scalar_one()
            )
        token = self.session.get(
            AccessToken,
            access_token_id,
            populate_existing=True,
        )
        user = self.session.get(User, user_id, populate_existing=True)
        now = utc_now()
        return bool(
            token is not None
            and token.user_id == user_id
            and token.status == "active"
            and token.revoked_at is None
            and _as_utc(token.expires_at) > now
            and user is not None
            and user.status == "active"
            and user.deleted_at is None
        )

    def logout_current(
        self,
        *,
        token_digest: str,
        request_id: str,
    ) -> tuple[str, str | None, str | None, bool]:
        if self.is_postgresql:
            row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.logout_current("
                    ":token_digest,:request_id)"
                ),
                {"token_digest": token_digest, "request_id": request_id},
            ).one()
            return str(row.result_code), row.user_id, row.token_id, bool(row.changed)
        token = self.session.scalar(
            select(AccessToken).where(AccessToken.token_digest == token_digest)
        )
        if token is None:
            return "token_invalid", None, None, False
        changed = token.status == "active" and token.revoked_at is None
        if changed:
            token.status = "revoked"
            token.revoked_at = utc_now()
        self._audit(
            actor_user_id=token.user_id,
            action="identity.logout",
            resource_type="access_token",
            resource_id=token.id,
            request_id=request_id,
            details={"changed": changed},
        )
        return ("ok" if changed else "no_change"), token.user_id, token.id, changed

    def change_own_password(
        self,
        *,
        token_digest: str,
        expected_password_hash: str,
        new_password_hash: str,
        request_id: str,
    ) -> tuple[str, str | None, int]:
        if self.is_postgresql:
            row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.change_own_password("
                    ":token_digest,:expected_password_hash,:new_password_hash,"
                    ":request_id)"
                ),
                {
                    "token_digest": token_digest,
                    "expected_password_hash": expected_password_hash,
                    "new_password_hash": new_password_hash,
                    "request_id": request_id,
                },
            ).one()
            return str(row.result_code), row.user_id, int(row.revoked_count)
        token = self.session.scalar(
            select(AccessToken).where(AccessToken.token_digest == token_digest)
        )
        if token is None or token.status != "active":
            return "token_invalid", None, 0
        user = self.session.get(User, token.user_id)
        if user is None or user.password_hash != expected_password_hash:
            return "invalid_credentials", token.user_id, 0
        user.password_hash = new_password_hash
        revoked = 0
        now = utc_now()
        for active_token in self.session.scalars(
            select(AccessToken).where(
                AccessToken.user_id == user.id,
                AccessToken.status == "active",
            )
        ):
            active_token.status = "revoked"
            active_token.revoked_at = now
            revoked += 1
        self._audit(
            actor_user_id=user.id,
            action="identity.change_password",
            resource_type="user",
            resource_id=user.id,
            request_id=request_id,
            details={},
        )
        return "ok", user.id, revoked

    def reset_password(
        self,
        *,
        email: str,
        code_digest: str,
        new_password_hash: str,
        request_id: str,
    ) -> tuple[str, str | None, int]:
        if self.is_postgresql:
            row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.reset_password("
                    ":email,:code_digest,:new_password_hash,:request_id)"
                ),
                {"email": email, "code_digest": code_digest,
                 "new_password_hash": new_password_hash, "request_id": request_id},
            ).one()
            return str(row.result_code), row.user_id, int(row.revoked_count)
        now = utc_now()
        code = self.session.scalar(select(EmailVerificationCode).where(
            EmailVerificationCode.email == email,
            EmailVerificationCode.purpose == "password_reset",
            EmailVerificationCode.delivery_status == "sent",
            EmailVerificationCode.used_at.is_(None),
            EmailVerificationCode.expires_at > now,
            EmailVerificationCode.code_digest == code_digest,
        ).order_by(EmailVerificationCode.created_at.desc()))
        if code is None:
            return "invalid_or_expired_code", None, 0
        user = self.session.scalar(select(User).where(
            User.email == email, User.status == "active", User.deleted_at.is_(None),
        ))
        if user is None or not user.password_hash:
            return "invalid_or_expired_code", None, 0
        user.password_hash = new_password_hash
        code.used_at = now
        revoked = 0
        for token in self.session.scalars(select(AccessToken).where(
            AccessToken.user_id == user.id, AccessToken.status == "active",
            AccessToken.revoked_at.is_(None),
        )):
            token.status = "revoked"
            token.revoked_at = now
            revoked += 1
        self._audit(actor_user_id=user.id, action="identity.password_reset",
                    resource_type="user", resource_id=user.id,
                    request_id=request_id, details={})
        return "ok", user.id, revoked

    def revoke_authenticated_subject_tokens(
        self,
        *,
        token_digest: str,
        reason_code: str,
        request_id: str,
    ) -> tuple[str, str | None, int]:
        if self.is_postgresql:
            row = self.session.execute(
                text(
                    "SELECT * FROM "
                    "identity_api.revoke_authenticated_subject_tokens("
                    ":token_digest,:reason_code,:request_id)"
                ),
                {
                    "token_digest": token_digest,
                    "reason_code": reason_code,
                    "request_id": request_id,
                },
            ).one()
            return str(row.result_code), row.user_id, int(row.revoked_count)
        token = self.session.scalar(
            select(AccessToken).where(AccessToken.token_digest == token_digest)
        )
        if token is None or token.status != "active":
            return "token_invalid", None, 0
        now = utc_now()
        revoked = 0
        for active_token in self.session.scalars(
            select(AccessToken).where(
                AccessToken.user_id == token.user_id,
                AccessToken.status == "active",
            )
        ):
            active_token.status = "revoked"
            active_token.revoked_at = now
            revoked += 1
        self._audit(
            actor_user_id=token.user_id,
            action="identity.tokens_revoked",
            resource_type="user",
            resource_id=token.user_id,
            request_id=request_id,
            details={"reason_code": reason_code},
        )
        return "ok", token.user_id, revoked

    def grant_role_as_admin(
        self,
        *,
        actor_token_digest: str,
        target_email: str,
        role_code: str,
        scope_type: str,
        scope_id: str | None,
        request_id: str,
    ) -> dict[str, Any]:
        if self.is_postgresql:
            row = self.session.execute(
                text(
                    "SELECT * FROM identity_api.grant_role_as_admin("
                    ":actor_token_digest,:target_email,:role_code,:scope_type,"
                    ":scope_id,:request_id)"
                ),
                {
                    "actor_token_digest": actor_token_digest,
                    "target_email": target_email,
                    "role_code": role_code,
                    "scope_type": scope_type,
                    "scope_id": scope_id,
                    "request_id": request_id,
                },
            ).mappings().one()
            return dict(row)
        actor_token = self.session.scalar(
            select(AccessToken).where(
                AccessToken.token_digest == actor_token_digest,
                AccessToken.status == "active",
            )
        )
        if actor_token is None or not self.session.scalar(
            select(UserRole.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                UserRole.user_id == actor_token.user_id,
                Role.code == "admin",
                UserRole.scope_type == "system",
                UserRole.scope_id.is_(None),
            )
        ):
            return {"result_code": "token_invalid"}
        target = self.session.scalar(
            select(User).where(
                User.email == target_email,
                User.status == "active",
                User.deleted_at.is_(None),
            )
        )
        if target is None:
            return {"result_code": "not_found"}
        if target.id == actor_token.user_id:
            return {"result_code": "role_scope_invalid"}
        role = self.session.scalar(select(Role).where(Role.code == role_code))
        if role is None:
            raise RuntimeError("identity_role_seed_missing")
        normalized_scope_id: str | None = None
        if role_code == "admin":
            if scope_type != "system" or scope_id is not None:
                return {"result_code": "role_scope_invalid"}
        elif role_code == "teacher":
            if scope_type != "course" or not scope_id:
                return {"result_code": "role_scope_invalid"}
            course = self.session.get(Course, scope_id)
            enrollment = self.session.scalar(
                select(Enrollment.id).where(
                    Enrollment.user_id == target.id,
                    Enrollment.course_id == scope_id,
                    Enrollment.status == "active",
                )
            )
            if course is None or course.status != "active" or enrollment is None:
                return {"result_code": "role_scope_invalid"}
            normalized_scope_id = scope_id
        else:
            return {"result_code": "role_scope_invalid"}
        existing = self.session.scalar(
            select(UserRole.id).where(
                UserRole.user_id == target.id,
                UserRole.role_id == role.id,
                UserRole.scope_type == scope_type,
                UserRole.scope_id.is_(normalized_scope_id)
                if normalized_scope_id is None
                else UserRole.scope_id == normalized_scope_id,
            )
        )
        created = existing is None
        if created:
            assignment = UserRole(
                user_id=target.id,
                role_id=role.id,
                scope_type=scope_type,
                scope_id=normalized_scope_id,
            )
            self.session.add(assignment)
            self.session.flush()
        self._audit(
            actor_user_id=actor_token.user_id,
            action="identity.role_granted",
            resource_type="user_role",
            resource_id=target.id,
            request_id=request_id,
            details={"role": role_code, "scope_type": scope_type},
        )
        return {
            "result_code": "ok" if created else "no_change",
            "target_user_id": target.id,
            "role_code": role_code,
            "scope_type": scope_type,
            "scope_id": normalized_scope_id,
            "created": created,
        }

    def _audit(
        self,
        *,
        actor_user_id: str | None,
        action: str,
        resource_type: str,
        resource_id: str | None,
        request_id: str,
        details: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditEvent(
                actor_user_id=actor_user_id,
                action=action,
                outcome="succeeded",
                resource_type=resource_type,
                resource_id=resource_id,
                request_id=request_id,
                details=details,
            )
        )


__all__ = ["AuthenticatedIdentity", "IdentityDatabaseApi"]
