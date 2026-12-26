from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from os_agent_system.core.dependencies import get_db_session
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi


@dataclass(frozen=True)
class RoleAssignment:
    code: str
    scope_type: str
    scope_id: str | None


@dataclass(frozen=True)
class Principal:
    user_id: str
    access_token_id: str
    roles: frozenset[str]
    role_assignments: tuple[RoleAssignment, ...]
    email: str = ""


def student_roster_applies(principal: Principal, course_id: str | None) -> bool:
    if "student" not in principal.roles:
        return False
    if course_id is None:
        return True
    return any(
        assignment.code == "student"
        and ((assignment.scope_type == "system" and assignment.scope_id is None)
             or (assignment.scope_type == "course" and assignment.scope_id == course_id))
        for assignment in principal.role_assignments
    )


def digest_access_token(token: str, pepper: str) -> str:
    return hmac.new(
        pepper.encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _invalid_token() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "invalid_access_token"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_any_role(principal: Principal, *allowed_roles: str) -> None:
    if principal.roles.isdisjoint(allowed_roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "role_required",
                "allowed_roles": sorted(allowed_roles),
            },
        )


def require_role_scope(
    principal: Principal,
    role: str,
    scope_type: str,
    scope_id: str,
) -> None:
    authorized = any(
        assignment.code == role
        and (
            (assignment.scope_type == "system" and assignment.scope_id is None)
            or (
                assignment.scope_type == scope_type
                and assignment.scope_id == scope_id
            )
        )
        for assignment in principal.role_assignments
    )
    if not authorized:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "role_scope_required",
                "role": role,
                "scope_type": scope_type,
            },
        )


def require_production_security_ready(request: Request) -> None:
    settings = request.app.state.settings
    if settings.environment == "production" and not settings.security_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "production_security_unavailable"},
        )


def _authenticate_bearer(
    request: Request,
    db: Session,
    authorization: str | None,
) -> Principal:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "authentication_required"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = authorization.removeprefix("Bearer ").strip()
    pepper = request.app.state.settings.resolved_auth_token_pepper
    if not pepper:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "authentication_not_configured"},
        )
    identity = IdentityDatabaseApi(db).authenticate_access_token(
        token_digest=digest_access_token(token, pepper),
        touch=True,
    )
    if identity is None:
        raise _invalid_token()
    assignments = tuple(
        RoleAssignment(
            code=str(assignment["code"]),
            scope_type=str(assignment["scope_type"]),
            scope_id=(
                str(assignment["scope_id"])
                if assignment.get("scope_id") is not None
                else None
            ),
        )
        for assignment in identity.assignments
    )
    roles = frozenset(assignment.code for assignment in assignments)
    principal = Principal(
        user_id=identity.user_id,
        access_token_id=identity.access_token_id,
        roles=roles,
        role_assignments=assignments,
        email=identity.email,
    )
    # Public registration creates a provisional account. Until roster matching,
    # students may only access account and consent endpoints. Historical accounts
    # keep the same user ID and learning history when this gate is enabled.
    settings = request.app.state.settings
    if (
        settings.student_roster_required
        and "student" in roles
        and not request.url.path.startswith(("/api/v1/auth/", "/api/v1/pilot/"))
        and not ("teacher" in roles and request.url.path.startswith("/api/v1/teacher/"))
        and not ("admin" in roles and request.url.path.startswith("/api/v1/admin/"))
    ):
        if (not settings.school_final_course_id or not IdentityDatabaseApi(db)
                .student_roster_course_active(course_id=settings.school_final_course_id)):
            raise HTTPException(status_code=503, detail={"code": "student_roster_not_configured"})
        if student_roster_applies(principal, settings.school_final_course_id) and not (
            IdentityDatabaseApi(db).student_roster_bound(
                user_id=principal.user_id, access_token_id=principal.access_token_id,
                course_id=settings.school_final_course_id,
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "student_roster_binding_required"},
            )
    request.state.principal = principal
    return principal


def require_bearer_authentication(
    request: Request,
    db: Annotated[Session, Depends(get_db_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    return _authenticate_bearer(request, db, authorization)


def require_short_lived_bearer_authentication(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    with request.app.state.database.session_factory.begin() as db:
        return _authenticate_bearer(request, db, authorization)


CurrentPrincipal = Annotated[Principal, Depends(require_bearer_authentication)]
ShortLivedCurrentPrincipal = Annotated[
    Principal,
    Depends(require_short_lived_bearer_authentication),
]
