from __future__ import annotations

import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.main import create_identity_app
from os_agent_system.modules.identity import auth

ROOT = Path(__file__).resolve().parents[2]
IDENTITY_SQL = ROOT / "infra/postgres/identity-boundary.sql"

EXPECTED_FUNCTIONS = {
    "hit_auth_rate_limit",
    "prepare_registration_code",
    "prepare_password_reset_code",
    "finalize_registration_code_delivery",
    "register_student",
    "lookup_login",
    "issue_login_token",
    "authenticate_access_token",
    "lock_and_validate_token_subject",
    "logout_current",
    "change_own_password",
    "reset_password",
    "revoke_authenticated_subject_tokens",
    "grant_role_as_admin",
}


def test_postgres_http_register_logout_login_and_refresh() -> None:
    database_url = _postgres_url()
    database = Database(database_url)
    suffix = uuid4().hex[:12]
    email = f"relogin-{suffix}@example.test"
    course_code = f"OS-LOGIN-{suffix.upper()}"
    pepper = "postgres-login-fixture-pepper-0123456789"
    try:
        with database.engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.exec_driver_sql(IDENTITY_SQL.read_text(encoding="utf-8"))
                connection.execute(
                    text("INSERT INTO public.courses (id,code,title,status,created_at) "
                         "VALUES (:id,:code,'Login regression','active',now())"),
                    {"id": str(uuid4()), "code": course_code},
                )
                connection.execute(text("SET LOCAL ROLE os_agent_identity"))
                request_id = str(uuid4())
                code = connection.execute(
                    text("SELECT * FROM identity_api.prepare_registration_code("
                         ":email,:digest,15::smallint,:request)"),
                    {"email": email, "digest": auth.digest_verification_code(
                        email, "123456", pepper=pepper), "request": request_id},
                ).one()
                connection.execute(
                    text("SELECT * FROM identity_api.finalize_registration_code_delivery("
                         ":id,'sent',:request)"),
                    {"id": code.code_id, "request": request_id},
                )
                database.session_factory = sessionmaker(
                    bind=connection, expire_on_commit=False, autoflush=False,
                    join_transaction_mode="create_savepoint",
                )
                settings = Settings(
                    environment="test", database_url=database_url,
                    model_provider="disabled", auth_token_pepper=SecretStr(pepper),
                    cors_origins=["http://testserver"],
                )
                # The test owns the borrowed connection until the outer rollback.
                # App shutdown must not dispose its pool before it is returned.
                with closing(TestClient(create_identity_app(
                    settings=settings, database=database
                ))) as client:
                    registered = client.post("/api/v1/auth/register", json={
                        "email": email, "email_code": "123456",
                        "password": "Regression9!Pass", "course_code": course_code,
                    })
                    assert registered.status_code == 200
                    old_headers = {"Authorization": "Bearer " + registered.json()["access_token"]}
                    session = client.get("/api/v1/auth/session", headers=old_headers)
                    assert session.status_code == 200
                    logout = client.post("/api/v1/auth/logout", headers=old_headers)
                    assert logout.status_code == 200
                    revoked = client.get("/api/v1/auth/session", headers=old_headers)
                    assert revoked.status_code == 401
                    for address, password in [
                        (email, "Incorrect9!Pass"),
                        (f"missing-{suffix}@example.test", "Regression9!Pass"),
                    ]:
                        denied = client.post("/api/v1/auth/login", json={
                            "email": address, "password": password,
                        })
                        assert denied.status_code == 401
                        assert denied.json()["detail"]["code"] == "invalid_email_or_password"
                    logged_in = client.post("/api/v1/auth/login", json={
                        "email": email.upper(), "password": "Regression9!Pass",
                    })
                    assert logged_in.status_code == 200
                    headers = {"Authorization": "Bearer " + logged_in.json()["access_token"]}
                    for _ in range(2):
                        session = client.get("/api/v1/auth/session", headers=headers)
                        assert session.status_code == 200
                        assert session.json()["email"] == email
            finally:
                transaction.rollback()
    finally:
        database.engine.dispose()


def _postgres_url() -> str:
    database_url = os.environ.get("OS_AGENT_POSTGRES_TEST_URL")
    if not database_url:
        pytest.skip("OS_AGENT_POSTGRES_TEST_URL is required")
    return database_url


def test_identity_boundary_defines_the_frozen_function_surface() -> None:
    sql = IDENTITY_SQL.read_text(encoding="utf-8")

    for function_name in EXPECTED_FUNCTIONS:
        assert f"identity_api.{function_name}(" in sql
    assert sql.count("SECURITY DEFINER") >= len(EXPECTED_FUNCTIONS)
    assert sql.count("SET search_path = pg_catalog") >= len(EXPECTED_FUNCTIONS)
    assert "EXECUTE format(" not in sql
    assert "EXECUTE IMMEDIATE" not in sql


def test_identity_boundary_real_roles_functions_and_negative_acl() -> None:
    engine = create_engine(_postgres_url())
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(IDENTITY_SQL.read_text(encoding="utf-8"))

        with engine.connect() as connection:
            functions = connection.execute(
                text(
                    "SELECT p.proname, p.prosecdef, p.proconfig, r.rolname "
                    "FROM pg_proc p "
                    "JOIN pg_namespace n ON n.oid=p.pronamespace "
                    "JOIN pg_roles r ON r.oid=p.proowner "
                    "WHERE n.nspname='identity_api'"
                )
            ).all()
            assert {row.proname for row in functions} == EXPECTED_FUNCTIONS
            assert all(row.prosecdef is True for row in functions)
            assert all(row.proconfig == ["search_path=pg_catalog"] for row in functions)
            assert all(row.rolname == "os_agent_identity_owner" for row in functions)

            role_rows = connection.execute(
                text(
                    "SELECT rolname, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb "
                    "FROM pg_roles WHERE rolname IN "
                    "('os_agent_identity_owner','os_agent_identity') ORDER BY rolname"
                )
            ).all()
            assert role_rows == [
                ("os_agent_identity", True, False, False, False),
                ("os_agent_identity_owner", False, False, False, False),
            ]

            public_execute = connection.scalar(
                text(
                    "SELECT count(*) FROM pg_proc p "
                    "JOIN pg_namespace n ON n.oid=p.pronamespace "
                    "WHERE n.nspname='identity_api' "
                    "AND EXISTS (SELECT 1 FROM aclexplode(" 
                    "coalesce(p.proacl, acldefault('f', p.proowner))) acl "
                    "WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE')"
                )
            )
            assert public_execute == 0

        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.execute(text("SET LOCAL ROLE os_agent_runtime"))
                runtime_functions = set(
                    connection.execute(
                        text(
                            "SELECT p.proname FROM pg_proc p "
                            "JOIN pg_namespace n ON n.oid=p.pronamespace "
                            "WHERE n.nspname='identity_api' "
                            "AND has_function_privilege("
                            "current_user,p.oid,'EXECUTE')"
                        )
                    ).scalars()
                )
                assert runtime_functions == {
                    "authenticate_access_token",
                    "lock_and_validate_token_subject",
                    "revoke_authenticated_subject_tokens",
                }
                for statement in (
                    "SELECT password_hash FROM public.users LIMIT 1",
                    "SELECT token_digest FROM public.access_tokens LIMIT 1",
                    "UPDATE public.users SET password_hash='x' WHERE false",
                    "INSERT INTO public.user_roles "
                    "(id,user_id,role_id,scope_type,scope_id) "
                    "VALUES ('x','x','x','system',NULL)",
                ):
                    connection.execute(text("SAVEPOINT identity_acl_probe"))
                    with pytest.raises(DBAPIError) as denied:
                        connection.execute(text(statement))
                    assert denied.value.orig.sqlstate == "42501"
                    connection.execute(text("ROLLBACK TO SAVEPOINT identity_acl_probe"))
                    connection.execute(text("RELEASE SAVEPOINT identity_acl_probe"))
            finally:
                transaction.rollback()

        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                connection.execute(text("SET LOCAL ROLE os_agent_identity"))
                identity_functions = set(
                    connection.execute(
                        text(
                            "SELECT p.proname FROM pg_proc p "
                            "JOIN pg_namespace n ON n.oid=p.pronamespace "
                            "WHERE n.nspname='identity_api' "
                            "AND has_function_privilege("
                            "current_user,p.oid,'EXECUTE')"
                        )
                    ).scalars()
                )
                assert identity_functions == EXPECTED_FUNCTIONS
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def test_identity_functions_register_and_authenticate_without_table_dml() -> None:
    engine = create_engine(_postgres_url())
    suffix = uuid4().hex[:12]
    course_id = str(uuid4())
    email = f"identity-{suffix}@example.com"
    request_id = str(uuid4())
    code_digest = "a" * 64
    token_digest = "b" * 64
    try:
        with engine.connect() as connection:
            transaction = connection.begin()
            try:
                # Keep SQL installation, fixtures and role changes rollback-only.
                connection.exec_driver_sql(IDENTITY_SQL.read_text(encoding="utf-8"))
                connection.execute(
                    text(
                        "INSERT INTO public.courses "
                        "(id,code,title,status,created_at) "
                        "VALUES (:id,:code,'Identity boundary','active',now())"
                    ),
                    {"id": course_id, "code": f"OS-ID-{suffix.upper()}"},
                )
                connection.execute(text("SET LOCAL ROLE os_agent_identity"))
                prepared = connection.execute(
                    text(
                        "SELECT * FROM identity_api.prepare_registration_code("
                        ":email,:digest,15::smallint,:request_id)"
                    ),
                    {"email": email, "digest": code_digest, "request_id": request_id},
                ).one()
                assert prepared.result_code == "ok"
                delivered = connection.execute(
                    text(
                        "SELECT * FROM "
                        "identity_api.finalize_registration_code_delivery("
                        ":code_id,'sent',:request_id)"
                    ),
                    {"code_id": prepared.code_id, "request_id": request_id},
                ).one()
                assert delivered.result_code == "ok"
                registered = connection.execute(
                    text(
                        "SELECT * FROM identity_api.register_student("
                        ":email,:code_digest,:password_hash,:course_code,"
                        ":token_digest,12::smallint,:request_id)"
                    ),
                    {
                        "email": email,
                        "code_digest": code_digest,
                        "password_hash": auth.hash_password("Boundary9!Pass"),
                        "course_code": f"OS-ID-{suffix.upper()}",
                        "token_digest": token_digest,
                        "request_id": request_id,
                    },
                ).one()
                assert registered.result_code == "ok"
                assert registered.roles == ["student"]

                authenticated = connection.execute(
                    text(
                        "SELECT * FROM identity_api.authenticate_access_token("
                        ":token_digest,true)"
                    ),
                    {"token_digest": token_digest},
                ).one()
                assert authenticated.user_id == registered.user_id
                assert authenticated.email == email

                # Registration returns a token without exercising password login.
                # Reproduce the actual student journey: logout, login, refresh.
                logged_out = connection.execute(
                    text("SELECT * FROM identity_api.logout_current(:digest,:request)"),
                    {"digest": token_digest, "request": request_id},
                ).one()
                assert logged_out.result_code == "ok"
                assert logged_out.changed is True
                assert connection.execute(
                    text("SELECT * FROM identity_api.authenticate_access_token(:digest,false)"),
                    {"digest": token_digest},
                ).first() is None
                missing = connection.execute(
                    text("SELECT * FROM identity_api.lookup_login(:email)"),
                    {"email": f"missing-{suffix}@example.com"},
                ).one()
                assert (missing.result_code, missing.user_id, missing.password_hash) == (
                    "not_found", None, None
                )
                lookup = connection.execute(
                    text("SELECT * FROM identity_api.lookup_login(:email)"),
                    {"email": f"  {email.upper()}  "},
                ).one()
                assert lookup.result_code == "ok"
                assert lookup.user_id == registered.user_id
                assert auth.verify_password("Boundary9!Pass", lookup.password_hash)
                assert not auth.verify_password("Wrong9!Pass", lookup.password_hash)
                login_digest = "d" * 64
                logged_in = connection.execute(
                    text(
                        "SELECT * FROM identity_api.issue_login_token("
                        ":email,:password_hash,:digest,12::smallint,:request)"
                    ),
                    {"email": email, "password_hash": lookup.password_hash,
                     "digest": login_digest, "request": request_id},
                ).one()
                assert logged_in.result_code == "ok"
                assert logged_in.user_id == registered.user_id
                for _ in range(2):
                    refreshed = connection.execute(
                        text("SELECT * FROM identity_api.authenticate_access_token(:digest,true)"),
                        {"digest": login_digest},
                    ).one()
                    assert refreshed.user_id == registered.user_id
                    assert refreshed.email == email

                connection.execute(text("SET LOCAL ROLE os_agent_runtime"))
                runtime_authenticated = connection.execute(
                    text(
                        "SELECT * FROM identity_api.authenticate_access_token("
                        ":token_digest,false)"
                    ),
                    {"token_digest": login_digest},
                ).one()
                assert runtime_authenticated.user_id == registered.user_id
                connection.execute(text("SET LOCAL ROLE os_agent_identity"))
                reset_digest = "e" * 64
                reset_prepared = connection.execute(
                    text(
                        "SELECT * FROM identity_api.prepare_password_reset_code("
                        ":email,:digest,15::smallint,:request)"
                    ),
                    {"email": email, "digest": reset_digest, "request": request_id},
                ).one()
                assert reset_prepared.result_code == "ok"
                reset_delivered = connection.execute(
                    text("SELECT * FROM identity_api.finalize_registration_code_delivery("
                         ":id,'sent',:request)"),
                    {"id": reset_prepared.code_id, "request": request_id},
                ).one()
                assert reset_delivered.result_code == "ok"
                reset = connection.execute(
                    text("SELECT * FROM identity_api.reset_password("
                         ":email,:digest,:password_hash,:request)"),
                    {"email": email, "digest": reset_digest,
                     "password_hash": auth.hash_password("Reset9!Pass"),
                     "request": request_id},
                ).one()
                assert reset.result_code == "ok"
                assert reset.user_id == registered.user_id
                assert reset.revoked_count >= 1
                assert connection.execute(
                    text("SELECT * FROM identity_api.authenticate_access_token(:digest,false)"),
                    {"digest": login_digest},
                ).first() is None
                replay = connection.execute(
                    text("SELECT * FROM identity_api.reset_password("
                         ":email,:digest,:password_hash,:request)"),
                    {"email": email, "digest": reset_digest,
                     "password_hash": auth.hash_password("Replay9!Pass"),
                     "request": request_id},
                ).one()
                assert replay.result_code == "invalid_or_expired_code"
                connection.execute(text("SET LOCAL ROLE os_agent_runtime"))
                connection.execute(text("SAVEPOINT issue_token_denied"))
                with pytest.raises(DBAPIError) as denied:
                    connection.execute(
                        text(
                            "SELECT * FROM identity_api.issue_login_token("
                            ":email,:password_hash,:token_digest,"
                            "12::smallint,:request_id)"
                        ),
                        {
                            "email": email,
                            "password_hash": auth.hash_password("Boundary9!Pass"),
                            "token_digest": "c" * 64,
                            "request_id": request_id,
                        },
                    )
                assert denied.value.orig.sqlstate == "42501"
                connection.execute(text("ROLLBACK TO SAVEPOINT issue_token_denied"))
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
