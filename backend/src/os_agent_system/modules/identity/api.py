from __future__ import annotations

import logging
import secrets
import smtplib
import ssl
from email.message import EmailMessage

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.exc import SQLAlchemyError

from os_agent_system.core.dependencies import DbSession
from os_agent_system.core.rate_limit import enforce_anonymous_rate_limit
from os_agent_system.core.security import (
    CurrentPrincipal,
    digest_access_token,
    require_any_role,
    require_bearer_authentication,
    student_roster_applies,
)
from os_agent_system.core.teacher_progress import teacher_progress_notice_ready
from os_agent_system.modules.identity import auth
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.identity.schemas import (
    ChangePasswordRequest,
    GrantRoleRead,
    GrantRoleRequest,
    LoginRead,
    LoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    RegisterRead,
    RegisterRequest,
    SendCodeRequest,
    SessionRead,
    StudentRosterBindRequest,
)

router = APIRouter(prefix="/auth", tags=["identity"])
admin_router = APIRouter(prefix="/admin/roles", tags=["identity-admin"])
logger = logging.getLogger(__name__)


# 匿名认证端点限流(次/分钟): 验证码 6 位数字空间 10^6, 按邮箱限额使暴破不可行。
_AUTH_SEND_CODE_EMAIL_PER_MINUTE = 3
_AUTH_SEND_CODE_IP_PER_MINUTE = 10
_AUTH_REGISTER_EMAIL_PER_MINUTE = 6
_AUTH_REGISTER_IP_PER_MINUTE = 10
_AUTH_LOGIN_EMAIL_PER_MINUTE = 10
_AUTH_LOGIN_IP_PER_MINUTE = 60
_AUTH_CHANGE_PW_PER_MINUTE = 5
_AUTH_RESET_EMAIL_PER_MINUTE = 3
_AUTH_RESET_IP_PER_MINUTE = 10


@router.get("/registration-policy", summary="注册所需的隐私说明")
def registration_policy(request: Request, db: DbSession) -> dict[str, str | bool]:
    settings = request.app.state.settings
    if not settings.student_roster_required:
        return {"required": False}
    if (not settings.school_final_course_id or not teacher_progress_notice_ready(settings)
            or not IdentityDatabaseApi(db).student_roster_course_active(
                course_id=settings.school_final_course_id)):
        raise HTTPException(status_code=503, detail={"code": "student_roster_not_configured"})
    return {
        "required": True,
        "consent_version": settings.pilot_consent_version,
        "policy_sha256": settings.pilot_consent_policy_sha256,
        "document": settings.resolved_pilot_consent_document,
    }


@router.post("/student-roster", summary="匹配课程名册")
def bind_student_roster(
    payload: StudentRosterBindRequest,
    request: Request,
    db: DbSession,
    principal: CurrentPrincipal,
) -> dict[str, bool]:
    require_any_role(principal, "student")
    settings = request.app.state.settings
    if not settings.student_roster_required:
        raise HTTPException(status_code=404, detail={"code": "student_roster_disabled"})
    if (not settings.school_final_course_id or not teacher_progress_notice_ready(settings)
            or not IdentityDatabaseApi(db).student_roster_course_active(
                course_id=settings.school_final_course_id)):
        raise HTTPException(status_code=503, detail={"code": "student_roster_not_configured"})
    if not student_roster_applies(principal, settings.school_final_course_id):
        raise HTTPException(status_code=403, detail={"code": "student_roster_scope_required"})
    enforce_anonymous_rate_limit(
        request, subject_key=f"user:{principal.user_id}", scope="student-roster-bind",
        limit_per_minute=5,
    )
    if request.client is not None:
        enforce_anonymous_rate_limit(
            request, subject_key=f"ip:{request.client.host}", scope="student-roster-bind-ip",
            limit_per_minute=30,
        )
    try:
        result = IdentityDatabaseApi(db).bind_student_roster(
            user_id=principal.user_id, access_token_id=principal.access_token_id,
            course_id=settings.school_final_course_id,
            student_number=payload.student_number, full_name=payload.full_name,
            consent_version=settings.pilot_consent_version,
            policy_sha256=settings.pilot_consent_policy_sha256,
        )
    except SQLAlchemyError as error:
        logger.error("roster binding database failure error_type=%s", type(error).__name__)
        raise HTTPException(
            status_code=503, detail={"code": "student_roster_unavailable"}
        ) from None
    if result == "consent_required":
        raise HTTPException(status_code=403, detail={"code": "student_roster_consent_required"})
    if result == "not_matched":
        raise HTTPException(status_code=400, detail={"code": "student_roster_not_matched"})
    if result != "ok":
        raise HTTPException(status_code=503, detail={"code": "student_roster_unavailable"})
    return {"bound": True}


def _require_system_admin(principal: CurrentPrincipal) -> None:
    if not any(
        assignment.code == "admin"
        and assignment.scope_type == "system"
        and assignment.scope_id is None
        for assignment in principal.role_assignments
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "system_admin_required"},
        )


def _send_verification_email(
    request: Request,
    email: str,
    code: str | None,
    purpose: str = "注册",
) -> None:
    settings = request.app.state.settings
    smtp_user = settings.auth_smtp_user
    smtp_auth = settings.resolved_auth_smtp_auth
    if not smtp_user or not smtp_auth:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "auth_email_not_configured"},
        )
    message: EmailMessage | None = None
    if code is not None:
        message = EmailMessage()
        message["Subject"] = "[操作系统课程智能体] 邮箱验证码"
        message["From"] = smtp_user
        message["To"] = email
        message.set_content(
            f"你的{purpose}验证码是: {code}\n\n"
            f"验证码 {settings.auth_code_ttl_minutes} 分钟内有效, 请勿泄露给他人.\n"
            "(此邮件由操作系统课程智能体自动发送)",
            subtype="plain",
            charset="utf-8",
        )
    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(
        settings.auth_smtp_host,
        settings.auth_smtp_port,
        context=context,
        timeout=25,
    ) as server:
        server.login(smtp_user, smtp_auth)
        if message is not None:
            server.send_message(message)


def _new_access_token() -> str:
    return f"osa_{secrets.token_urlsafe(32)}"


def _deliver_password_reset_email(
    request: Request,
    *,
    email: str,
    code: str | None,
    code_id: str | None,
    request_id: str,
) -> None:
    """Run after the neutral HTTP response; no account state leaks to callers."""
    delivery_status = "sent"
    try:
        _send_verification_email(request, email, code, "密码重置")
    except (HTTPException, smtplib.SMTPException, OSError):
        delivery_status = "failed"
    if code_id is None:
        return
    try:
        with request.app.state.database.session_factory.begin() as db:
            result = IdentityDatabaseApi(db).finalize_registration_code_delivery(
                code_id=code_id,
                delivery_status=delivery_status,
                request_id=request_id,
            )
            if result != "ok":
                logger.error("password-reset delivery finalization failed")
    except Exception as error:
        logger.error(
            "password-reset delivery persistence failed error_type=%s", type(error).__name__
        )


def _current_token_digest(request: Request) -> str:
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "authentication_required"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    plaintext = authorization.removeprefix("Bearer ").strip()
    pepper = request.app.state.settings.resolved_auth_token_pepper
    return digest_access_token(plaintext, pepper)


@router.post(
    "/send-code",
    response_model=None,
    summary="向注册邮箱发送验证码",
)
def send_verification_code(
    payload: SendCodeRequest,
    request: Request,
    db: DbSession,
) -> dict[str, bool]:
    settings = request.app.state.settings
    if settings.self_registration_closed:
        raise HTTPException(403, detail={"code": "self_registration_closed"})
    email = str(payload.email).lower().strip()
    # 匿名端点限流: 按邮箱 + 按 IP 双维度, 防验证码暴破辅助/邮件轰炸/SMTP DoS。
    enforce_anonymous_rate_limit(
        request,
        subject_key=f"email:{email}",
        scope="auth-send-code",
        limit_per_minute=_AUTH_SEND_CODE_EMAIL_PER_MINUTE,
    )
    if request.client is not None:
        enforce_anonymous_rate_limit(
            request,
            subject_key=f"ip:{request.client.host}",
            scope="auth-send-code-ip",
            limit_per_minute=_AUTH_SEND_CODE_IP_PER_MINUTE,
        )
    code_pepper = settings.resolved_auth_token_pepper
    if not code_pepper:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "auth_verification_not_configured"},
        )
    code = auth.new_verification_code()
    result_code, code_id = IdentityDatabaseApi(db).prepare_registration_code(
        email=email,
        code_digest=auth.digest_verification_code(
            email,
            code,
            pepper=code_pepper,
        ),
        ttl_minutes=settings.auth_code_ttl_minutes,
        request_id=request.state.request_id,
    )
    if result_code not in {"ok", "no_change"}:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "auth_verification_unavailable"},
        )
    delivered_code = code if code_id is not None else None
    db.commit()
    try:
        _send_verification_email(request, email, delivered_code, "注册")
    except HTTPException:
        if code_id is not None:
            IdentityDatabaseApi(db).finalize_registration_code_delivery(
                code_id=code_id,
                delivery_status="failed",
                request_id=request.state.request_id,
            )
            db.commit()
        raise
    except (smtplib.SMTPException, OSError):
        if code_id is not None:
            IdentityDatabaseApi(db).finalize_registration_code_delivery(
                code_id=code_id,
                delivery_status="failed",
                request_id=request.state.request_id,
            )
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "verification_email_not_sent"},
        ) from None
    if code_id is not None:
        delivery_result = IdentityDatabaseApi(
            db
        ).finalize_registration_code_delivery(
            code_id=code_id,
            delivery_status="sent",
            request_id=request.state.request_id,
        )
        if delivery_result != "ok":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "auth_verification_unavailable"},
            )
    return {"sent": True}


@router.post(
    "/password-reset/send-code",
    response_model=None,
    summary="向已注册邮箱发送密码重置验证码",
)
def send_password_reset_code(
    payload: PasswordResetRequest,
    request: Request,
    db: DbSession,
    background_tasks: BackgroundTasks,
) -> dict[str, bool]:
    settings = request.app.state.settings
    email = str(payload.email).lower().strip()
    enforce_anonymous_rate_limit(
        request, subject_key=f"email:{email}", scope="auth-password-reset",
        limit_per_minute=_AUTH_RESET_EMAIL_PER_MINUTE,
    )
    if request.client is not None:
        enforce_anonymous_rate_limit(
            request, subject_key=f"ip:{request.client.host}",
            scope="auth-password-reset-ip", limit_per_minute=_AUTH_RESET_IP_PER_MINUTE,
        )
    pepper = settings.resolved_auth_token_pepper
    if not pepper:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail={"code": "auth_verification_not_configured"})
    code = auth.new_verification_code()
    result_code, code_id = IdentityDatabaseApi(db).prepare_password_reset_code(
        email=email, code_digest=auth.digest_verification_code(email, code, pepper=pepper),
        ttl_minutes=settings.auth_code_ttl_minutes, request_id=request.state.request_id,
    )
    if result_code not in {"ok", "no_change"}:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail={"code": "auth_verification_unavailable"})
    delivered_code = code if code_id is not None else None
    db.commit()
    background_tasks.add_task(
        _deliver_password_reset_email,
        request,
        email=email,
        code=delivered_code,
        code_id=code_id,
        request_id=request.state.request_id,
    )
    return {"sent": True}


@router.post(
    "/password-reset/confirm",
    response_model=None,
    summary="用邮箱验证码重置密码，并吊销旧会话",
)
def confirm_password_reset(
    payload: PasswordResetConfirmRequest,
    request: Request,
    db: DbSession,
) -> dict[str, bool]:
    settings = request.app.state.settings
    email = str(payload.email).lower().strip()
    enforce_anonymous_rate_limit(
        request, subject_key=f"email:{email}", scope="auth-password-reset-confirm",
        limit_per_minute=_AUTH_RESET_EMAIL_PER_MINUTE,
    )
    if request.client is not None:
        enforce_anonymous_rate_limit(
            request,
            subject_key=f"ip:{request.client.host}",
            scope="auth-password-reset-confirm-ip",
            limit_per_minute=_AUTH_RESET_IP_PER_MINUTE,
        )
    result_code, _user_id, _revoked_count = IdentityDatabaseApi(db).reset_password(
        email=email,
        code_digest=auth.digest_verification_code(
            email, payload.email_code, pepper=settings.resolved_auth_token_pepper),
        new_password_hash=auth.hash_password(payload.new_password),
        request_id=request.state.request_id,
    )
    if result_code != "ok":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail={"code": "invalid_or_expired_verification_code"})
    return {"reset": True}


@router.post(
    "/register",
    response_model=RegisterRead,
    summary="公开自助注册(学生): 需邮箱验证码",
)
def register_account(
    payload: RegisterRequest,
    request: Request,
    db: DbSession,
) -> RegisterRead:
    settings = request.app.state.settings
    if settings.self_registration_closed:
        raise HTTPException(403, detail={"code": "self_registration_closed"})
    email = str(payload.email).lower().strip()
    if settings.student_roster_required:
        if (not settings.school_final_course_id or not teacher_progress_notice_ready(settings)
                or not IdentityDatabaseApi(db).student_roster_course_active(
                    course_id=settings.school_final_course_id)):
            raise HTTPException(status_code=503, detail={"code": "student_roster_not_configured"})
        if (
            not payload.student_number or not payload.full_name or payload.accepted is not True
            or payload.consent_version != settings.pilot_consent_version
            or payload.policy_sha256 != settings.pilot_consent_policy_sha256
        ):
            raise HTTPException(
                status_code=422, detail={"code": "student_roster_registration_required"}
            )
    # 匿名端点限流: 验证码试错空间被按邮箱限额压到 10^6 不可枚举。
    enforce_anonymous_rate_limit(
        request,
        subject_key=f"email:{email}",
        scope="auth-register",
        limit_per_minute=_AUTH_REGISTER_EMAIL_PER_MINUTE,
    )
    if request.client is not None:
        enforce_anonymous_rate_limit(
            request,
            subject_key=f"ip:{request.client.host}",
            scope="auth-register-ip",
            limit_per_minute=_AUTH_REGISTER_IP_PER_MINUTE,
        )
    plaintext = _new_access_token()
    identity = IdentityDatabaseApi(db)
    register = (
        identity.register_student_matched
        if settings.student_roster_required else identity.register_student
    )
    roster_args = ({
        "course_id": settings.school_final_course_id,
        "student_number": payload.student_number, "full_name": payload.full_name,
        "consent_version": payload.consent_version, "policy_sha256": payload.policy_sha256,
    } if settings.student_roster_required else {})
    try:
        result = register(
            email=email,
            code_digest=auth.digest_verification_code(
                email,
                payload.email_code,
                pepper=settings.resolved_auth_token_pepper,
            ),
            password_hash=auth.hash_password(payload.password),
            course_code=payload.course_code,
            token_digest=digest_access_token(
                plaintext,
                settings.resolved_auth_token_pepper,
            ),
            token_ttl_hours=settings.auth_login_token_hours,
            request_id=request.state.request_id,
            **roster_args,
        )
    except SQLAlchemyError as error:
        if not settings.student_roster_required:
            raise
        logger.error("roster registration database failure error_type=%s", type(error).__name__)
        raise HTTPException(status_code=503, detail={"code": "registration_unavailable"}) from None
    result_code = str(result.get("result_code"))
    if result_code == "invalid_or_expired_code":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_or_expired_verification_code"},
        )
    if result_code == "email_already_registered":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "email_already_registered"},
        )
    if result_code == "course_unavailable":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "unknown_course", "course_code": payload.course_code},
        )
    if result_code == "student_roster_not_matched":
        raise HTTPException(status_code=400, detail={"code": "student_roster_not_matched"})
    if result_code != "ok":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "registration_unavailable"},
        )
    expiry = result["expires_at"]
    return RegisterRead(
        user_id=str(result["user_id"]),
        email=email,
        scope_type="course",
        scope_id=str(result["course_id"]),
        access_token=plaintext,
        expires_at=expiry.isoformat(),
        roles=[str(role) for role in result.get("roles", [])],
    )


@router.post(
    "/login",
    response_model=LoginRead,
    summary="邮箱 + 密码登录",
)
def login_account(
    payload: LoginRequest,
    request: Request,
    db: DbSession,
) -> LoginRead:
    settings = request.app.state.settings
    email = str(payload.email).lower().strip()
    # 匿名端点限流: 抑制在线密码撞库。
    if request.client is not None:
        enforce_anonymous_rate_limit(
            request,
            subject_key=f"ip:{request.client.host}",
            scope="auth-login-ip",
            limit_per_minute=_AUTH_LOGIN_IP_PER_MINUTE,
        )
    enforce_anonymous_rate_limit(
        request,
        subject_key=f"email:{email}",
        scope="auth-login",
        limit_per_minute=_AUTH_LOGIN_EMAIL_PER_MINUTE,
    )
    result_code, _user_id, password_hash = IdentityDatabaseApi(db).lookup_login(
        email=email
    )
    if result_code != "ok" or not password_hash:
        # 等价 scrypt 计算, 避免时延泄露"邮箱是否存在"。
        auth.perform_equivalent_password_work()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_email_or_password"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not auth.verify_password(payload.password, password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_email_or_password"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    plaintext = _new_access_token()
    result = IdentityDatabaseApi(db).issue_login_token(
        email=email,
        expected_password_hash=password_hash,
        token_digest=digest_access_token(
            plaintext,
            settings.resolved_auth_token_pepper,
        ),
        token_ttl_hours=settings.auth_login_token_hours,
        request_id=request.state.request_id,
    )
    if result.get("result_code") != "ok":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_email_or_password"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    expiry = result["expires_at"]
    return LoginRead(
        user_id=str(result["user_id"]),
        email=email,
        access_token=plaintext,
        expires_at=expiry.isoformat(),
        roles=[str(role) for role in result.get("roles", [])],
    )


@router.get(
    "/session",
    response_model=SessionRead,
    summary="读取当前登录身份与角色",
)
def read_account_session(
    principal: CurrentPrincipal,
) -> SessionRead:
    return SessionRead(
        user_id=principal.user_id,
        email=principal.email,
        roles=sorted(principal.roles),
    )


@router.post(
    "/logout",
    response_model=None,
    summary="注销当前 access-token",
)
def logout_account(
    principal: CurrentPrincipal,
    request: Request,
    db: DbSession,
) -> dict[str, bool]:
    del principal
    IdentityDatabaseApi(db).logout_current(
        token_digest=_current_token_digest(request),
        request_id=request.state.request_id,
    )
    return {"logged_out": True}


@router.post(
    "/change-password",
    response_model=None,
    summary="修改登录密码(成功后吊销该用户全部会话, 需重新登录)",
    dependencies=[Depends(require_bearer_authentication)],
)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    db: DbSession,
    principal: CurrentPrincipal,
) -> dict[str, bool]:
    enforce_anonymous_rate_limit(
        request,
        subject_key=principal.user_id,
        scope="auth-change-pw",
        limit_per_minute=_AUTH_CHANGE_PW_PER_MINUTE,
    )
    lookup_code, _user_id, password_hash = IdentityDatabaseApi(db).lookup_login(
        email=principal.email
    )
    if lookup_code != "ok" or not password_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "password_change_not_available"},
        )
    if not auth.verify_password(payload.current_password, password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "current_password_mismatch"},
        )
    result_code, _changed_user_id, _revoked_count = IdentityDatabaseApi(
        db
    ).change_own_password(
        token_digest=_current_token_digest(request),
        expected_password_hash=password_hash,
        new_password_hash=auth.hash_password(payload.new_password),
        request_id=request.state.request_id,
    )
    if result_code != "ok":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "identity_changed_retry_login"},
        )
    return {"changed": True}


@admin_router.post(
    "/grant",
    response_model=GrantRoleRead,
    summary="系统开发者授予 teacher/admin 角色",
    dependencies=[Depends(require_bearer_authentication)],
)
def grant_role(
    payload: GrantRoleRequest,
    request: Request,
    principal: CurrentPrincipal,
    db: DbSession,
) -> GrantRoleRead:
    _require_system_admin(principal)
    email = payload.email.strip().lower()
    if payload.role == "admin" and payload.scope_type != "system":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "admin_role_requires_system_scope"},
        )
    result = IdentityDatabaseApi(db).grant_role_as_admin(
        actor_token_digest=_current_token_digest(request),
        target_email=email,
        role_code=payload.role,
        scope_type=payload.scope_type,
        scope_id=payload.scope_id,
        request_id=request.state.request_id,
    )
    result_code = str(result.get("result_code"))
    if result_code == "not_found":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "user_not_found"},
        )
    if result_code == "role_scope_invalid":
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
                if payload.scope_type == "course"
                else status.HTTP_400_BAD_REQUEST
            ),
            detail={
                "code": (
                    "course_scope_not_found"
                    if payload.scope_type == "course"
                    else "role_scope_invalid"
                )
            },
        )
    if result_code not in {"ok", "no_change"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "system_admin_required"},
        )
    return GrantRoleRead(
        user_id=str(result["target_user_id"]),
        email=email,
        role=str(result["role_code"]),
        scope_type=str(result["scope_type"]),
        scope_id=(str(result["scope_id"]) if result.get("scope_id") else None),
    )
