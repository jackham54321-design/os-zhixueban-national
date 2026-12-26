from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from uuid import uuid4

from fastapi import APIRouter, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text
from sqlalchemy.engine import make_url

from os_agent_system import __version__
from os_agent_system.core.config import (
    EXPECTED_ALEMBIC_REVISION,
    EXPECTED_PRODUCTION_DATABASE_CLUSTER,
    Settings,
    get_settings,
)
from os_agent_system.core.database import Database
from os_agent_system.modules.ai.gateway import DisabledModelGateway
from os_agent_system.modules.ai.qwen import (
    ModelGatewayConfigurationError,
    build_model_gateway,
)
from os_agent_system.modules.audit.service import record_audit_event
from os_agent_system.modules.content.assets import (
    ContentAssetRootRegistry,
    configured_content_asset_roots,
)
from os_agent_system.modules.content.validator import sha256_asset_tree
from os_agent_system.modules.identity.api import (
    admin_router as identity_admin_router,
)
from os_agent_system.modules.identity.api import router as identity_auth_router
from os_agent_system.modules.learning.api import router as learning_router
from os_agent_system.modules.learning.exam_training_api import router as exam_training_router
from os_agent_system.modules.pilot.api import router as pilot_router
from os_agent_system.modules.qa.api import router as qa_router
from os_agent_system.modules.qa.course_agent_api import router as course_agent_router
from os_agent_system.modules.qa.course_agent_hybrid import (
    ScopedHybridRetriever,
    SemanticEncoder,
    UnavailableRetriever,
)
from os_agent_system.modules.qa.local_semantic_model import LazyLocalSemanticModel
from os_agent_system.modules.qa.onnx_semantic_model import PrecomputedDocumentEncoder
from os_agent_system.modules.release.deployment_manifest import (
    runtime_package_identity,
)

logger = logging.getLogger(__name__)
_QA_SHUTDOWN_GRACE_SECONDS = 5.0

PRODUCTION_READINESS_TABLES = (
    "content_versions",
    "course_path_content_bindings",
    "data_deletion_requests",
    "learning_sessions",
    "teaching_content_blocks",
    "exam_practice_attempts",
    "exam_practice_draft_revisions",
    "exam_practice_submissions",
    "exam_practice_review_items",
)

PRODUCTION_READINESS_INDEXES = (
    ("exam_practice_attempts", "ix_exam_practice_attempts_user_id"),
    ("exam_practice_attempts", "ix_exam_practice_attempts_course_id"),
    ("exam_practice_attempts", "ix_exam_practice_attempts_content_version_id"),
    ("exam_practice_draft_revisions", "ix_exam_practice_draft_revisions_attempt_id"),
    ("exam_practice_submissions", "ix_exam_practice_submissions_attempt_id"),
    ("exam_practice_review_items", "ix_exam_practice_review_items_submission_id"),
)

PRODUCTION_IDENTITY_FUNCTIONS = (
    "identity_api.hit_auth_rate_limit(text,text,smallint)",
    "identity_api.prepare_registration_code(text,text,smallint,text)",
    "identity_api.prepare_password_reset_code(text,text,smallint,text)",
    "identity_api.finalize_registration_code_delivery(text,text,text)",
    "identity_api.register_student(text,text,text,text,text,smallint,text)",
    "identity_api.lookup_login(text)",
    "identity_api.issue_login_token(text,text,text,smallint,text)",
    "identity_api.authenticate_access_token(text,boolean)",
    "identity_api.lock_and_validate_token_subject(text,text)",
    "identity_api.logout_current(text,text)",
    "identity_api.change_own_password(text,text,text,text)",
    "identity_api.reset_password(text,text,text,text)",
    "identity_api.revoke_authenticated_subject_tokens(text,text,text)",
    "identity_api.grant_role_as_admin(text,text,text,text,text,text)",
    "identity_api.student_roster_course_active(text)",
    "identity_api.student_roster_bound(text,text,text)",
    "identity_api.bind_student_roster(text,text,text,text,text,text,text)",
    "identity_api.register_student_matched(text,text,text,text,text,smallint,text,text,text,text,text,text)",
)

PRODUCTION_RUNTIME_IDENTITY_FUNCTIONS = (
    "identity_api.authenticate_access_token(text,boolean)",
    "identity_api.lock_and_validate_token_subject(text,text)",
    "identity_api.revoke_authenticated_subject_tokens(text,text,text)",
    "identity_api.student_roster_course_active(text)",
    "identity_api.student_roster_bound(text,text,text)",
    "identity_api.teacher_cohort_roster_identities(text,text,text,text,text[])",
)
PRODUCTION_IDENTITY_CONTRACT_SIZE = 21

PRODUCTION_IDENTITY_READY_URL = "http://127.0.0.1:8011/health/ready"
_SAFE_IDENTITY_READINESS_REASONS = frozenset({
    "TimeoutError", "OperationalError", "InterfaceError", "RuntimeError",
    "security_configuration", "database_backend_not_postgresql", "database_role_mismatch",
    "database_password_in_url", "database_host_not_local", "database_name_missing",
    "database_identity_mismatch", "database_role_privileges", "identity_database_privileges",
})


def _identity_service_is_ready() -> bool:
    """Fail closed unless the loopback-only identity process is fully ready."""
    try:
        with urlopen(PRODUCTION_IDENTITY_READY_URL, timeout=2) as response:
            if response.status != status.HTTP_200_OK:
                logger.warning("identity readiness returned HTTP %s", response.status)
                return False
            payload = json.loads(response.read(1024))
    except HTTPError as error:
        reason = "other"
        try:
            body = json.loads(error.read(1024))
            candidate = body.get("reason") if isinstance(body, dict) else None
            if candidate in _SAFE_IDENTITY_READINESS_REASONS:
                reason = candidate
        except Exception:
            # Diagnostics must not turn a failed readiness check into a 500.
            pass
        logger.warning("identity readiness returned HTTP %s, reason=%s", error.code, reason)
        return False
    except URLError as error:
        logger.warning("identity readiness network failure=%s", type(error.reason).__name__)
        return False
    except (OSError, ValueError, TypeError) as error:
        logger.warning("identity readiness failure=%s", type(error).__name__)
        return False
    if not isinstance(payload, dict) or payload.get("status") != "ready":
        logger.warning("identity readiness returned an invalid response")
        return False
    return True


def _production_database_url_error(
    database_url: str,
    *,
    expected_role: str,
) -> str | None:
    try:
        parsed = make_url(database_url)
    except Exception:
        return "database_url_invalid"
    if parsed.get_backend_name() != "postgresql":
        return "database_backend_not_postgresql"
    if parsed.username != expected_role:
        return "database_role_mismatch"
    if parsed.password is not None:
        return "database_password_in_url"
    if parsed.host not in {None, "127.0.0.1", "::1"}:
        return "database_host_not_local"
    if not parsed.database:
        return "database_name_missing"
    return None


class _DenialAudits:
    """Keep synchronous FK/commit waits out of the loop and dependency worker pool."""

    def __init__(self) -> None:
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="denial-audit")
        self.slots = threading.BoundedSemaphore(12)

    async def persist(self, write: Callable[[], None]) -> None:
        if not self.slots.acquire(blocking=False):
            raise RuntimeError("denial audit queue full")

        def run() -> None:
            try:
                write()
            finally:
                self.slots.release()

        try:
            result = asyncio.get_running_loop().run_in_executor(self.executor, run)
        except BaseException:
            self.slots.release()
            raise
        # Cancellation of the HTTP request must not cancel a queued audit.
        await asyncio.shield(result)


def _create_app(
    *,
    resolved_settings: Settings,
    resolved_database: Database,
    database_url: str,
    app_kind: str,
) -> FastAPI:
    gateway_configuration_error = False
    try:
        resolved_model_gateway = build_model_gateway(resolved_settings)
    except ModelGatewayConfigurationError:
        resolved_model_gateway = DisabledModelGateway()
        gateway_configuration_error = True

    audits: _DenialAudits | None = None

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> Any:
        try:
            yield
        finally:
            nonlocal audits
            if audits is not None:
                try:
                    await asyncio.wait_for(
                        asyncio.to_thread(audits.executor.shutdown, wait=True), timeout=20
                    )
                except TimeoutError:
                    logger.warning("Denial audit shutdown still waiting for active work")
                audits = None

            def close_resources() -> None:
                try:
                    close = getattr(application.state.model_gateway, "close", None)
                    if callable(close):
                        close()
                finally:
                    resolved_database.engine.dispose()

            qa_workers = getattr(application.state, "global_qa_workers", None)
            if qa_workers is None:
                close_resources()
            else:
                finished = threading.Event()
                failures: list[Exception] = []

                def finish_workers() -> None:
                    try:
                        qa_workers[0].shutdown(wait=True, cancel_futures=True)
                        memory_workers = getattr(
                            application.state, "global_qa_memory_workers", None
                        )
                        if memory_workers is not None:
                            memory_workers.shutdown()
                        close_resources()
                    except Exception as error:
                        failures.append(error)
                        logger.warning("QA shutdown cleanup failed=%s", type(error).__name__)
                    finally:
                        finished.set()

                threading.Thread(
                    target=finish_workers, name="global-qa-shutdown", daemon=True
                ).start()
                deadline = asyncio.get_running_loop().time() + _QA_SHUTDOWN_GRACE_SECONDS
                while not finished.is_set() and asyncio.get_running_loop().time() < deadline:
                    await asyncio.sleep(0.05)
                if not finished.is_set():
                    logger.warning("QA shutdown still waiting for active work")
                elif failures:
                    raise failures[0]

    application = FastAPI(
        title="操作系统课程智能体综合系统 API",
        version=__version__,
        description="Versioned learning evidence, stage progression and remediation.",
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.database = resolved_database
    application.state.database_url = database_url
    application.state.app_kind = app_kind
    application.state.model_gateway = resolved_model_gateway
    application.state.model_gateway_configuration_error = gateway_configuration_error
    application.state.course_agent_retriever = None
    if resolved_settings.global_qa_retrieval_mode == "hybrid":
        index_file = resolved_settings.global_qa_retrieval_index_file
        index_digest = resolved_settings.global_qa_retrieval_index_sha256
        invalid_index = (index_file is not None or index_digest is not None) and (
            index_file is None
            or index_digest is None
            or resolved_settings.global_qa_retrieval_model_kind != "bge-small-zh-v1.5-onnx"
        )
        if resolved_settings.global_qa_retrieval_min_similarity is None or invalid_index:
            application.state.course_agent_retriever = UnavailableRetriever()
        else:
            encoder: SemanticEncoder = LazyLocalSemanticModel(
                resolved_settings.global_qa_retrieval_model_dir,
                resolved_settings.global_qa_retrieval_model_kind,
                device=resolved_settings.global_qa_retrieval_device,
            )
            if index_file is not None and index_digest is not None:
                encoder = PrecomputedDocumentEncoder(encoder, index_file, index_digest)
            application.state.course_agent_retriever = ScopedHybridRetriever(
                encoder,
                minimum_similarity=resolved_settings.global_qa_retrieval_min_similarity,
                batch_size=(
                    2 if resolved_settings.global_qa_retrieval_model_kind
                    == "qwen3-embedding-0.6b" else 8
                ),
            )
    application.state.content_asset_registry = ContentAssetRootRegistry()
    application.state.runtime_package_identity = runtime_package_identity()

    @application.middleware("http")
    async def add_request_id(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        if app_kind != "identity" and response.status_code in {
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
            status.HTTP_429_TOO_MANY_REQUESTS,
        }:
            principal = getattr(request.state, "principal", None)
            nonlocal audits

            def persist_denial() -> None:
                with request.app.state.database.session_factory.begin() as audit_db:
                    if audit_db.get_bind().dialect.name == "postgresql":
                        audit_db.execute(text("SET LOCAL lock_timeout = '3000ms'"))
                        audit_db.execute(text("SET LOCAL statement_timeout = '5000ms'"))
                    record_audit_event(
                        audit_db,
                        request,
                        actor_user_id=(str(principal.user_id) if principal is not None else None),
                        action="http_access_denied",
                        outcome=str(response.status_code),
                        resource_type="http_route",
                        resource_id=request.url.path,
                        details={
                            "method": request.method,
                            "path": request.url.path,
                            "status_code": response.status_code,
                        },
                    )

            try:
                if audits is None:
                    audits = _DenialAudits()
                await audits.persist(persist_denial)
            except Exception as error:
                logger.error(
                    "access-denial audit persistence failed request_id=%s error_type=%s",
                    request_id,
                    type(error).__name__,
                )
        return response

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )

    health = APIRouter(tags=["system"])
    runtime_system = APIRouter(tags=["system"])
    identity_system = APIRouter(tags=["system"])

    @health.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @health.get("/health/ready")
    def ready(request: Request) -> JSONResponse:
        try:
            with request.app.state.database.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception as error:
            logger.warning("readiness database unavailable=%s", type(error).__name__)
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "not_ready",
                    "database": "unavailable",
                    "reason": error.__class__.__name__,
                },
            )
        current: Settings = request.app.state.settings
        if current.environment == "production" and not current.security_ready:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "not_ready",
                    "database": "available",
                    "security": "unavailable",
                    "reason": "security_configuration",
                },
            )
        if (
            current.environment == "production"
            and app_kind != "identity"
            and not current.model_ready
        ):
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "not_ready",
                    "database": "available",
                    "model": "unavailable",
                    "reason": "model_configuration",
                },
            )
        if current.environment == "production":
            expected_role = "os_agent_identity" if app_kind == "identity" else "os_agent_runtime"
            configured_url = str(request.app.state.database_url)
            database_url_error = _production_database_url_error(
                configured_url,
                expected_role=expected_role,
            )
            if database_url_error is not None:
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={
                        "status": "not_ready",
                        "database": "misconfigured",
                        "reason": database_url_error,
                    },
                )
            try:
                with request.app.state.database.engine.connect() as connection:
                    identity = connection.execute(
                        text(
                            """
                            SELECT
                                current_database(),
                                current_user,
                                session_user,
                                inet_server_addr()::text,
                                current_setting('cluster_name'),
                                rolcanlogin,
                                rolsuper,
                                rolcreatedb,
                                rolcreaterole,
                                rolinherit,
                                rolreplication,
                                rolbypassrls
                            FROM pg_roles
                            WHERE rolname = current_user
                            """
                        )
                    ).one()
                    function_contract_count = int(
                        connection.execute(
                            text(
                                "SELECT count(*) FROM pg_proc p "
                                "JOIN pg_namespace n ON n.oid=p.pronamespace "
                                "JOIN pg_roles r ON r.oid=p.proowner "
                                "WHERE n.nspname='identity_api' "
                                "AND p.prosecdef "
                                "AND p.proconfig=ARRAY['search_path=pg_catalog'] "
                                "AND r.rolname='os_agent_identity_owner' "
                                "AND NOT EXISTS (SELECT 1 FROM aclexplode("
                                "coalesce(p.proacl,acldefault('f',p.proowner))) acl "
                                "WHERE acl.grantee=0 "
                                "AND acl.privilege_type='EXECUTE')"
                            )
                        ).scalar_one()
                    )
                    required_functions = (
                        PRODUCTION_RUNTIME_IDENTITY_FUNCTIONS
                        if app_kind != "identity"
                        else PRODUCTION_IDENTITY_FUNCTIONS
                    )
                    granted_function_count = int(
                        connection.execute(
                            text(
                                "SELECT count(*) FROM pg_proc p "
                                "JOIN pg_namespace n ON n.oid=p.pronamespace "
                                "WHERE n.nspname='identity_api' "
                                "AND has_function_privilege("
                                "current_user,p.oid,'EXECUTE')"
                            )
                        ).scalar_one()
                    )
                    identity_functions_ready = all(
                        bool(
                            connection.execute(
                                text(
                                    "SELECT has_function_privilege("
                                    "current_user, :signature, 'EXECUTE')"
                                ),
                                {"signature": signature},
                            ).scalar_one()
                        )
                        for signature in required_functions
                    )
                    raw_identity_privileges_absent = bool(
                        connection.execute(
                            text(
                                "SELECT "
                                "NOT has_table_privilege(current_user,'users','SELECT') "
                                "AND NOT has_column_privilege("
                                "current_user,'users','email','SELECT') "
                                "AND NOT has_column_privilege("
                                "current_user,'users','password_hash','SELECT') "
                                "AND NOT has_table_privilege("
                                "current_user,'access_tokens','SELECT') "
                                "AND NOT has_column_privilege("
                                "current_user,'access_tokens','token_digest','SELECT') "
                                "AND NOT has_table_privilege("
                                "current_user,'users','INSERT') "
                                "AND NOT has_table_privilege("
                                "current_user,'user_roles','INSERT')"
                            )
                        ).scalar_one()
                    )
                    revision = None
                    if app_kind != "identity":
                        revision = connection.execute(
                            text("SELECT version_num FROM alembic_version")
                        ).scalar_one()
                        for table_name in PRODUCTION_READINESS_TABLES:
                            connection.execute(text(f'SELECT 1 FROM "{table_name}" LIMIT 0'))
                        for table_name, index_name in PRODUCTION_READINESS_INDEXES:
                            exists = connection.execute(
                                text(
                                    "SELECT 1 FROM pg_indexes "
                                    "WHERE schemaname=current_schema() "
                                    "AND tablename=:table_name AND indexname=:index_name"
                                ),
                                {"table_name": table_name, "index_name": index_name},
                            ).scalar()
                            if exists != 1:
                                raise RuntimeError("runtime_index_missing")
                        for table_name, privilege in (
                            ("exam_practice_attempts", "SELECT"),
                            ("exam_practice_attempts", "INSERT"),
                            ("exam_practice_draft_revisions", "SELECT"),
                            ("exam_practice_draft_revisions", "INSERT"),
                            ("exam_practice_submissions", "SELECT"),
                            ("exam_practice_submissions", "INSERT"),
                            ("exam_practice_review_items", "SELECT"),
                            ("exam_practice_review_items", "INSERT"),
                        ):
                            if not connection.execute(
                                text(
                                    "SELECT has_table_privilege("
                                    "current_user, :table_name, :privilege)"
                                ),
                                {"table_name": table_name, "privilege": privilege},
                            ).scalar():
                                raise RuntimeError("runtime_exam_training_grants_missing")
                        for table_name, columns in (
                            (
                                "exam_practice_attempts",
                                (
                                    "answer_drafts",
                                    "revision",
                                    "status",
                                    "last_submission_id",
                                    "updated_at",
                                ),
                            ),
                            (
                                "exam_practice_submissions",
                                ("reference_viewed", "ai_assisted", "self_reviews"),
                            ),
                            ("exam_practice_review_items", ("status", "reason")),
                        ):
                            for column_name in columns:
                                if not connection.execute(
                                    text(
                                    "SELECT has_column_privilege("
                                    "current_user, :table_name, :column_name, 'UPDATE')"
                                    ),
                                    {"table_name": table_name, "column_name": column_name},
                                ).scalar():
                                    raise RuntimeError("runtime_exam_training_grants_missing")
            except Exception as error:
                logger.warning(
                    "readiness schema or privileges unavailable=%s", type(error).__name__,
                )
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={
                        "status": "not_ready",
                        "database": "available",
                        "migration": "unavailable",
                        "reason": error.__class__.__name__,
                    },
                )
            configured_database = make_url(configured_url).database
            if (
                str(identity[0]) != configured_database
                or str(identity[1]) != expected_role
                or str(identity[2]) != expected_role
                or str(identity[4]) != EXPECTED_PRODUCTION_DATABASE_CLUSTER
            ):
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={
                        "status": "not_ready",
                        "database": "misconfigured",
                        "reason": "database_identity_mismatch",
                    },
                )
            if identity[5] is not True or any(bool(value) for value in identity[6:]):
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={
                        "status": "not_ready",
                        "database": "misconfigured",
                        "reason": "database_role_privileges",
                    },
                )
            if app_kind != "identity" and str(revision) != EXPECTED_ALEMBIC_REVISION:
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={
                        "status": "not_ready",
                        "database": "available",
                        "migration": "stale",
                        "reason": "alembic_revision_mismatch",
                    },
                )
            if (
                function_contract_count != PRODUCTION_IDENTITY_CONTRACT_SIZE
                or granted_function_count != len(required_functions)
                or not identity_functions_ready
                or not raw_identity_privileges_absent
            ):
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={
                        "status": "not_ready",
                        "database": "misconfigured",
                        "reason": "identity_database_privileges",
                    },
                )
            if app_kind == "runtime" and not _identity_service_is_ready():
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={
                        "status": "not_ready",
                        "database": "available",
                        "identity": "unavailable",
                        "reason": "identity_service_unavailable",
                    },
                )
        return JSONResponse(content={"status": "ready", "database": "available"})

    @runtime_system.get(
        "/internal/deployment-attestation",
        include_in_schema=False,
    )
    def deployment_attestation(request: Request) -> JSONResponse:
        current: Settings = request.app.state.settings
        client_host = request.client.host if request.client is not None else ""
        if current.environment == "production" and (
            client_host not in {"127.0.0.1", "::1"} or "x-forwarded-for" in request.headers
        ):
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={"detail": "not found"},
            )
        try:
            with request.app.state.database.engine.connect() as connection:
                revision = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                required_asset_digests = sorted(
                    {
                        str(value)
                        for value in connection.execute(
                            text(
                                "SELECT DISTINCT cv.assets_sha256 "
                                "FROM content_versions cv "
                                "WHERE cv.id IN ("
                                "SELECT c.current_content_version_id "
                                "FROM courses c "
                                "WHERE c.status = 'active' "
                                "AND c.current_content_version_id IS NOT NULL "
                                "UNION "
                                "SELECT b.content_version_id "
                                "FROM course_path_content_bindings b "
                                "JOIN courses c ON c.id = b.course_id "
                                "WHERE c.status = 'active' "
                                "AND b.status IN ('active', 'draft') "
                                "UNION "
                                "SELECT ls.content_version_id "
                                "FROM learning_sessions ls "
                                "JOIN courses c ON c.id = ls.course_id "
                                "WHERE c.status = 'active'"
                                ")"
                            )
                        ).scalars()
                        if isinstance(value, str) and len(value) == 64
                    }
                )
            runtime_asset_roots = []
            for root in configured_content_asset_roots(current):
                resolved = root.resolve(strict=True)
                if not resolved.is_dir():
                    raise ValueError("configured content asset root is unavailable")
                tree_digest, file_count = sha256_asset_tree(resolved)
                runtime_asset_roots.append(
                    {
                        "path": str(resolved),
                        "assets_sha256": tree_digest,
                        "file_count": file_count,
                    }
                )
            runtime_asset_roots.sort(key=lambda item: (item["assets_sha256"], item["path"]))
        except Exception:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": "unavailable"},
                headers={"Cache-Control": "no-store"},
            )
        # Bind both the code loaded at worker startup and the package currently
        # on disk. Equality catches both an old worker over new files and disk
        # mutation after a correctly restarted worker.
        startup_identity = dict(request.app.state.runtime_package_identity)
        identity = runtime_package_identity()
        identity.update(
            schema_version="os-agent-runtime-attestation-v1",
            alembic_revision=str(revision),
            database_content_asset_sha256s=required_asset_digests,
            runtime_content_asset_roots=runtime_asset_roots,
            startup_package_sha256=startup_identity.get("package_sha256"),
            startup_package_file_count=startup_identity.get("package_file_count"),
            startup_import_origin=startup_identity.get("import_origin"),
            startup_process_started_at=startup_identity.get("process_started_at"),
            current_disk_package_sha256=identity.get("package_sha256"),
            current_disk_package_file_count=identity.get("package_file_count"),
            course_retrieval={
                "mode": current.global_qa_retrieval_mode,
                "model_kind": current.global_qa_retrieval_model_kind,
                "backend": (
                    type(request.app.state.course_agent_retriever).__name__
                    if request.app.state.course_agent_retriever is not None else None
                ),
                "document_index_configured": isinstance(
                    getattr(request.app.state.course_agent_retriever, "encoder", None),
                    PrecomputedDocumentEncoder,
                ),
                "configured_index_sha256": current.global_qa_retrieval_index_sha256,
                "ort_telemetry_disabled": os.environ.get("ORT_DISABLE_TELEMETRY") == "1",
                "graph_enabled": current.global_qa_graph_enabled,
            },
        )
        return JSONResponse(
            content=identity,
            headers={"Cache-Control": "no-store"},
        )

    @identity_system.get(
        "/internal/deployment-attestation",
        include_in_schema=False,
    )
    def identity_deployment_attestation(request: Request) -> JSONResponse:
        current: Settings = request.app.state.settings
        client_host = request.client.host if request.client is not None else ""
        if current.environment == "production" and (
            client_host not in {"127.0.0.1", "::1"} or "x-forwarded-for" in request.headers
        ):
            return JSONResponse(
                status_code=status.HTTP_404_NOT_FOUND,
                content={"detail": "not found"},
            )
        try:
            startup_identity = dict(request.app.state.runtime_package_identity)
            current_identity = runtime_package_identity()
            payload = {
                **current_identity,
                "schema_version": "os-agent-identity-attestation-v1",
                "startup_package_sha256": startup_identity.get("package_sha256"),
                "startup_package_file_count": startup_identity.get("package_file_count"),
                "startup_import_origin": startup_identity.get("import_origin"),
                "startup_process_started_at": startup_identity.get("process_started_at"),
                "current_disk_package_sha256": current_identity.get("package_sha256"),
                "current_disk_package_file_count": current_identity.get("package_file_count"),
            }
        except Exception:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": "unavailable"},
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse(
            content=payload,
            headers={"Cache-Control": "no-store"},
        )

    @runtime_system.get("/api/v1/system/capabilities")
    def capabilities(request: Request) -> dict[str, Any]:
        current: Settings = request.app.state.settings
        workbook = current.content_workbook
        asset_summary = request.app.state.content_asset_registry.summary(current)
        return {
            "architecture": {
                "frontend": "vue3-typescript",
                "backend": "fastapi-modular-monolith",
                "database": "postgresql-pgvector",
            },
            "runtime": {
                "environment": current.environment,
                "database_kind": current.database_kind,
                "model_provider": current.model_provider,
                "model_ready": current.model_ready,
                "security_ready": current.security_ready,
            },
            "content": {
                "workbook_configured": workbook is not None,
                "workbook_exists": bool(workbook and workbook.is_file()),
                "assets_configured": asset_summary["configured_root_count"] > 0,
                "assets_exist": (
                    asset_summary["existing_root_count"] == asset_summary["configured_root_count"]
                    and asset_summary["existing_root_count"] > 0
                ),
                **asset_summary,
            },
        }

    application.include_router(health)
    if app_kind == "identity":
        application.include_router(identity_system)
    if app_kind in {"identity", "combined"}:
        application.include_router(identity_admin_router, prefix="/api/v1")
        application.include_router(identity_auth_router, prefix="/api/v1")
    if app_kind in {"runtime", "combined"}:
        application.include_router(runtime_system)
        application.include_router(learning_router, prefix="/api/v1")
        application.include_router(exam_training_router, prefix="/api/v1")
        application.include_router(pilot_router, prefix="/api/v1")
        application.include_router(qa_router, prefix="/api/v1")
        application.include_router(course_agent_router, prefix="/api/v1")
        if (resolved_settings.course_library_dir is not None
                and resolved_settings.environment in ("development", "test")):
            from os_agent_system.course_kit.host import install
            install(application, resolved_settings.course_library_dir)
    return application


def create_runtime_app(
    settings: Settings | None = None,
    database: Database | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    resolved_database = database or Database(resolved_settings.database_url, runtime=True)
    return _create_app(
        resolved_settings=resolved_settings,
        resolved_database=resolved_database,
        database_url=resolved_settings.database_url,
        app_kind="runtime",
    )


def create_identity_app(
    settings: Settings | None = None,
    database: Database | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    identity_database_url = (
        resolved_settings.identity_database_url or resolved_settings.database_url
    )
    resolved_database = database or Database(identity_database_url)
    return _create_app(
        resolved_settings=resolved_settings,
        resolved_database=resolved_database,
        database_url=identity_database_url,
        app_kind="identity",
    )


def create_app(
    settings: Settings | None = None,
    database: Database | None = None,
) -> FastAPI:
    """Backward-compatible combined app for local fixtures and unit tests."""
    resolved_settings = settings or get_settings()
    resolved_database = database or Database(resolved_settings.database_url)
    return _create_app(
        resolved_settings=resolved_settings,
        resolved_database=resolved_database,
        database_url=resolved_settings.database_url,
        app_kind="combined",
    )


app = create_runtime_app()
