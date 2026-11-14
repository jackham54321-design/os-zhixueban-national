from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.core.config import Settings
from os_agent_system.core.dependencies import DbSession, get_db_session
from os_agent_system.core.rate_limit import enforce_short_lived_pilot_rate_limit
from os_agent_system.core.security import (
    CurrentPrincipal,
    Principal,
    ShortLivedCurrentPrincipal,
    digest_access_token,
    require_any_role,
    require_short_lived_bearer_authentication,
    student_roster_applies,
)
from os_agent_system.core.teacher_progress import read_class_learning_notice
from os_agent_system.modules.audit.service import record_audit_event
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.pilot.learning_access import (
    WithdrawalCheckUnavailable,
    journal_withdrawn_users,
)
from os_agent_system.modules.pilot.models import (
    DataDeletionRequest,
    PilotConsentEvent,
    subject_tombstone_sha256,
)
from os_agent_system.modules.pilot.schemas import (
    ConsentEventRead,
    ConsentGrantRequest,
    ConsentPolicyRead,
    PilotStatusRead,
    WithdrawalRead,
    WithdrawalRequest,
)
from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal, MemoryJournalError
from os_agent_system.modules.qa.agent_request_lock import (
    AgentRequestLocks,
    AgentWorkAbsent,
    AgentWorkUnavailable,
    hold_dispatch_until_transaction_end,
)

router = APIRouter(
    prefix="/pilot",
    tags=["pilot"],
    dependencies=[
        Depends(require_short_lived_bearer_authentication),
        Depends(enforce_short_lived_pilot_rate_limit),
    ],
)
WithdrawalDbSession = Annotated[Session, Depends(get_db_session, scope="function")]


def _require_current_consent_configuration(request: Request) -> None:
    if not request.app.state.settings.security_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "pilot_consent_not_configured"},
        )


def _guard_agent_dispatch_until_transaction_end(
    db: Session, principal: Principal, settings: Settings
) -> None:
    """Keep account withdrawal ordered with a possible in-flight agent send."""
    eligible = (
        settings.global_qa_enabled
        and principal.user_id in settings.global_qa_allowed_user_ids
    )
    path = settings.global_qa_memory_journal_file
    if path is None:
        if not eligible:
            return
        raise HTTPException(status_code=503, detail={"code": "global_qa_temporarily_unavailable"})
    try:
        journal = MemoryJournal(path, settings.resolved_auth_token_pepper)
        hold_dispatch_until_transaction_end(
            db, AgentRequestLocks(path.parent), journal.owner_key(principal.user_id),
            existing_only=not eligible,
        )
    except AgentWorkAbsent:
        if not eligible:
            return
        raise HTTPException(
            status_code=503, detail={"code": "global_qa_temporarily_unavailable"}
        ) from None
    except (MemoryJournalError, AgentWorkUnavailable):
        raise HTTPException(
            status_code=503, detail={"code": "global_qa_temporarily_unavailable"}
        ) from None

@router.get("/policy", response_model=ConsentPolicyRead, response_model_exclude_unset=True)
def read_policy(
    principal: CurrentPrincipal,
    request: Request,
) -> ConsentPolicyRead:
    require_any_role(principal, "student", "teacher")
    _require_current_consent_configuration(request)
    settings = request.app.state.settings
    notice = {}
    if settings.learning_notice_only:
        document = read_class_learning_notice(settings)
        if not document:
            raise HTTPException(503, detail={"code": "learning_notice_not_configured"})
        notice["learning_notice"] = document
    return ConsentPolicyRead(
        consent_version=settings.pilot_consent_version,
        policy_sha256=settings.pilot_consent_policy_sha256,
        document=settings.resolved_pilot_consent_document,
        **notice,
    )


@router.get("/status", response_model=PilotStatusRead, response_model_exclude_unset=True)
def read_status(
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> PilotStatusRead:
    require_any_role(principal, "student", "teacher")
    _require_current_consent_configuration(request)
    settings = request.app.state.settings
    consent = db.scalar(
        select(PilotConsentEvent)
        .where(PilotConsentEvent.user_id == principal.user_id)
        .order_by(
            PilotConsentEvent.occurred_at.desc(),
            PilotConsentEvent.id.desc(),
        )
        .limit(1)
    )
    deletion_request = db.scalar(
        select(DataDeletionRequest)
        .where(DataDeletionRequest.user_id == principal.user_id)
        .order_by(
            DataDeletionRequest.requested_at.desc(),
            DataDeletionRequest.id.desc(),
        )
        .limit(1)
    )
    current_granted = bool(
        consent is not None
        and consent.consent_version == settings.pilot_consent_version
        and consent.policy_sha256 == settings.pilot_consent_policy_sha256
        and consent.decision == "granted"
    )
    if (settings.student_roster_required and "student" in principal.roles
            and (not settings.school_final_course_id
                 or not IdentityDatabaseApi(db).student_roster_course_active(
                     course_id=settings.school_final_course_id))):
        raise HTTPException(status_code=503, detail={"code": "student_roster_not_configured"})
    roster_required = bool(
        settings.student_roster_required
        and student_roster_applies(principal, settings.school_final_course_id)
    )
    roster_bound = bool(roster_required and settings.school_final_course_id
        and IdentityDatabaseApi(db).student_roster_bound(
        user_id=principal.user_id, access_token_id=principal.access_token_id,
        course_id=settings.school_final_course_id,
    )
    )
    learning_access = {}
    if settings.learning_notice_only and "student" in principal.roles:
        try:
            journal_withdrawn = bool(journal_withdrawn_users(settings, [principal.user_id]))
        except WithdrawalCheckUnavailable as error:
            raise HTTPException(503, detail={"code": "withdrawal_check_unavailable"}) from error
        learning_access["learning_access_allowed"] = (
            not journal_withdrawn
            and (consent is None or consent.decision != "withdrawn")
            and (deletion_request is None
                 or deletion_request.status not in ("pending", "in_progress"))
        )
    return PilotStatusRead(
        roles=sorted(principal.roles),
        current_consent_granted=current_granted,
        latest_consent_decision=consent.decision if consent is not None else None,
        deletion_request_status=(
            deletion_request.status if deletion_request is not None else None
        ),
        **learning_access,
        **({"roster_required": True, "roster_bound": roster_bound} if roster_required else {}),
    )


@router.post(
    "/consents",
    response_model=ConsentEventRead,
    status_code=status.HTTP_201_CREATED,
)
def grant_consent(
    payload: ConsentGrantRequest,
    db: DbSession,
    principal: CurrentPrincipal,
    request: Request,
) -> PilotConsentEvent:
    require_any_role(principal, "student")
    _require_current_consent_configuration(request)
    if not IdentityDatabaseApi(db).lock_and_validate_token_subject(
        access_token_id=principal.access_token_id,
        user_id=principal.user_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_access_token"},
        )
    open_deletion_request = db.scalar(
        select(DataDeletionRequest.id)
        .where(
            DataDeletionRequest.user_id == principal.user_id,
            DataDeletionRequest.status.in_(("pending", "in_progress")),
        )
        .limit(1)
    )
    if open_deletion_request is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "deletion_request_open"},
        )
    settings = request.app.state.settings
    if (
        payload.consent_version != settings.pilot_consent_version
        or payload.policy_sha256 != settings.pilot_consent_policy_sha256
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "consent_document_mismatch"},
        )
    event = PilotConsentEvent(
        user_id=principal.user_id,
        consent_version=payload.consent_version,
        policy_sha256=payload.policy_sha256,
        decision="granted",
        adult_confirmed=payload.adult_confirmed,
        recorded_via="self_service",
    )
    db.add(event)
    db.flush()
    record_audit_event(
        db,
        request,
        actor_user_id=principal.user_id,
        action="pilot_consent_granted",
        outcome="success",
        resource_type="pilot_consent_event",
        resource_id=event.id,
        details={
            "consent_version": event.consent_version,
            "policy_sha256": event.policy_sha256,
        },
    )
    return event


@router.post(
    "/withdrawals",
    response_model=WithdrawalRead,
    status_code=status.HTTP_201_CREATED,
)
def withdraw_consent(
    payload: WithdrawalRequest,
    db: WithdrawalDbSession,
    principal: ShortLivedCurrentPrincipal,
    request: Request,
) -> WithdrawalRead:
    require_any_role(principal, "student")
    settings = request.app.state.settings
    if not IdentityDatabaseApi(db).lock_and_validate_token_subject(
        access_token_id=principal.access_token_id,
        user_id=principal.user_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_access_token"},
        )
    _guard_agent_dispatch_until_transaction_end(db, principal, settings)
    latest_consent = db.scalar(
        select(PilotConsentEvent)
        .where(PilotConsentEvent.user_id == principal.user_id)
        .order_by(
            PilotConsentEvent.occurred_at.desc(),
            PilotConsentEvent.id.desc(),
        )
        .limit(1)
    )
    event = PilotConsentEvent(
        user_id=principal.user_id,
        consent_version=(
            latest_consent.consent_version
            if latest_consent is not None
            else settings.pilot_consent_version
        ),
        policy_sha256=(
            latest_consent.policy_sha256
            if latest_consent is not None
            else settings.pilot_consent_policy_sha256
        ),
        decision="withdrawn",
        adult_confirmed=False,
        recorded_via="self_service",
    )
    # The subject lock above serializes self-service withdrawals for this user;
    # the partial unique index also prevents two open requests. The runtime
    # role intentionally has no UPDATE privilege on deletion requests.
    deletion_request = db.scalar(
        select(DataDeletionRequest)
        .where(
            DataDeletionRequest.user_id == principal.user_id,
            DataDeletionRequest.status.in_(("pending", "in_progress")),
        )
        .order_by(DataDeletionRequest.requested_at, DataDeletionRequest.id)
        .limit(1)
    )
    if deletion_request is None:
        deletion_request = DataDeletionRequest(
            user_id=principal.user_id,
            subject_tombstone_sha256=subject_tombstone_sha256(
                principal.user_id
            ),
            status="pending",
            requested_via="self_service",
        )
        db.add(deletion_request)
    db.add(event)
    db.flush()
    authorization = request.headers.get("Authorization", "")
    plaintext_token = authorization.removeprefix("Bearer ").strip()
    IdentityDatabaseApi(db).revoke_authenticated_subject_tokens(
        token_digest=digest_access_token(
            plaintext_token,
            request.app.state.settings.resolved_auth_token_pepper,
        ),
        reason_code="pilot_consent_withdrawn",
        request_id=request.state.request_id,
    )
    record_audit_event(
        db,
        request,
        actor_user_id=principal.user_id,
        action="pilot_consent_withdrawn",
        outcome="success",
        resource_type="data_deletion_request",
        resource_id=deletion_request.id,
        details={
            "consent_version": event.consent_version,
            "policy_sha256": event.policy_sha256,
        },
    )
    return WithdrawalRead(
        consent_decision=event.decision,
        deletion_request_id=deletion_request.id,
        deletion_request_status=deletion_request.status,
    )
