from __future__ import annotations

import hashlib
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event, select

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.core.types import utc_now
from os_agent_system.main import create_app
from os_agent_system.modules.content.models import (
    Course,
    Enrollment,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.identity import api as identity_api
from os_agent_system.modules.identity import auth
from os_agent_system.modules.identity.models import (
    AccessToken,
    EmailVerificationCode,
)

TEST_PEPPER = "auth-test-pepper-0123456789abcdef"


@pytest.fixture
def auth_database(tmp_path: Path) -> Generator[Database, None, None]:
    db = Database(f"sqlite+pysqlite:///{tmp_path / 'auth.db'}")
    from os_agent_system.core.database import Base

    Base.metadata.create_all(db.engine)
    with db.session_factory.begin() as session:
        course = Course(code="OS-PILOT", title="操作系统")
        session.add(course)
        session.flush()
        session.add_all(
            [
                Role(code="student", name="学生"),
                Role(code="teacher", name="教师"),
            ]
        )
        session.flush()
    yield db
    db.engine.dispose()


@pytest.fixture
def auth_client(auth_database: Database) -> Generator[TestClient, None, None]:
    consent_document = Path(auth_database.engine.url.database or "").parent / "pilot-consent.md"
    consent_document.write_text("# fixture\n", encoding="utf-8")
    settings = Settings(
        environment="test",
        database_url=str(auth_database.engine.url),
        cors_origins=["http://testserver"],
        model_provider="disabled",
        auth_token_pepper=SecretStr(TEST_PEPPER),
        pilot_consent_document_file=consent_document,
        auth_smtp_host="smtp.invalid",
        auth_smtp_port=465,
        auth_smtp_user="",
        auth_smtp_auth_file=None,
    )
    # 不做 Bearer 注入: auth 端点本身支持无 token
    with TestClient(create_app(settings=settings, database=auth_database)) as client:
        yield client


def _seed_code(
    database: Database,
    email: str,
    code: str = "123456",
    ttl_minutes: int = 15,
    purpose: str = "register",
) -> None:
    with database.session_factory.begin() as session:
        session.add(
            EmailVerificationCode(
                email=email,
                purpose=purpose,
                code_digest=auth.digest_verification_code(
                    email,
                    code,
                    pepper=TEST_PEPPER,
                ),
                expires_at=utc_now() + timedelta(minutes=ttl_minutes),
                delivery_status="sent",
            )
        )


def _seed_user(
    database: Database,
    email: str,
    password: str,
    roles: list[str],
) -> User:
    with database.session_factory.begin() as session:
        course = session.scalar(select(Course).where(Course.code == "OS-PILOT"))
        hashed = auth.hash_password(password)
        user = User(email=email, password_hash=hashed, status="active")
        session.add(user)
        session.flush()
        for code in roles:
            role = session.scalar(select(Role).where(Role.code == code))
            if role is None:
                role = Role(code=code, name=code)
                session.add(role)
                session.flush()
            session.add(
                UserRole(
                    user_id=user.id,
                    role_id=role.id,
                    scope_type="course",
                    scope_id=course.id,
                )
            )
        return user


def test_hash_password_verify_roundtrip() -> None:
    encoded = auth.hash_password("correct horse battery staple")
    assert encoded.startswith("scrypt$")
    assert auth.verify_password("correct horse battery staple", encoded)
    assert not auth.verify_password("wrong", encoded)
    assert not auth.verify_password("correct horse battery staple", None)
    assert not auth.verify_password("correct horse battery staple", "garbage")


def test_send_code_suppresses_existing_email_without_leaking(
    auth_client: TestClient,
    auth_database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_user(auth_database, "taken@example.com", "Str0ng!Pass", ["student"])
    deliveries: list[tuple[str, str | None]] = []
    monkeypatch.setattr(
        identity_api,
        "_send_verification_email",
        lambda _request, email, code, _purpose="注册": deliveries.append((email, code)),
    )
    response = auth_client.post(
        "/api/v1/auth/send-code", json={"email": "taken@example.com"}
    )
    # 反邮箱枚举: 已注册邮箱返回与成功一致的中性响应, 且不落任何新验证码行。
    assert response.status_code == 200
    assert response.json() == {"sent": True}
    assert deliveries == [("taken@example.com", None)]
    with auth_database.session_factory() as session:
        rows = session.scalars(
            select(EmailVerificationCode).where(
                EmailVerificationCode.email == "taken@example.com"
            )
        ).all()
        assert rows == []


def test_existing_account_probe_authenticates_smtp_without_sending_mail(
    auth_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    credential = tmp_path / "smtp-auth"
    credential.write_text("fixture-smtp-secret", encoding="utf-8")
    auth_client.app.state.settings.auth_smtp_user = "sender@example.com"
    auth_client.app.state.settings.auth_smtp_auth_file = credential
    sent_messages: list[object] = []

    class SmtpFixture:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args, kwargs

        def __enter__(self) -> SmtpFixture:
            return self

        def __exit__(self, *args: object) -> None:
            del args

        def login(self, user: str, password: str) -> None:
            assert user == "sender@example.com"
            assert password == "fixture-smtp-secret"

        def send_message(self, message: object) -> None:
            sent_messages.append(message)

    monkeypatch.setattr(identity_api.smtplib, "SMTP_SSL", SmtpFixture)

    identity_api._send_verification_email(
        type("RequestFixture", (), {"app": auth_client.app})(),
        "registered@example.com",
        None,
    )

    assert sent_messages == []


def test_send_code_fails_closed_without_smtp(auth_client: TestClient) -> None:
    response = auth_client.post(
        "/api/v1/auth/send-code", json={"email": "fresh@example.com"}
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "auth_email_not_configured"


def test_register_completes_with_valid_code(
    auth_client: TestClient, auth_database: Database
) -> None:
    email = "new@example.com"
    _seed_code(auth_database, email)
    response = auth_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "email_code": "123456",
            "password": "Str0ng!Pass",
            "course_code": "OS-PILOT",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == email
    assert body["scope_type"] == "course"
    assert body["access_token"].startswith("osa_")
    assert body["roles"] == ["student"]
    with auth_database.session_factory() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None
        assert user.status == "active"
        assert auth.verify_password("Str0ng!Pass", user.password_hash)


def test_register_rejects_bad_code(auth_client: TestClient, auth_database: Database) -> None:
    email = "badcode@example.com"
    _seed_code(auth_database, email, code="999999")
    response = auth_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "email_code": "123456",
            "password": "Str0ng!Pass",
            "course_code": "OS-PILOT",
        },
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_or_expired_verification_code"


def test_register_rejects_duplicate_email(
    auth_client: TestClient, auth_database: Database
) -> None:
    email = "dup@example.com"
    _seed_user(auth_database, email, "Str0ng!Pass", ["student"])
    _seed_code(auth_database, email)
    response = auth_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "email_code": "123456",
            "password": "Str0ng!Pass",
            "course_code": "OS-PILOT",
        },
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "email_already_registered"


def test_register_does_not_enumerate_existing_email_without_a_valid_code(
    auth_client: TestClient,
    auth_database: Database,
) -> None:
    _seed_user(auth_database, "known@example.com", "Str0ng!Pass", ["student"])
    payload = {
        "email_code": "000000",
        "password": "Str0ng!Pass",
        "course_code": "OS-PILOT",
    }

    known = auth_client.post(
        "/api/v1/auth/register",
        json={**payload, "email": "known@example.com"},
    )
    unknown = auth_client.post(
        "/api/v1/auth/register",
        json={**payload, "email": "unknown@example.com"},
    )

    assert known.status_code == unknown.status_code == 400
    assert known.json() == unknown.json() == {
        "detail": {"code": "invalid_or_expired_verification_code"}
    }


def test_send_code_releases_database_connection_before_smtp(
    auth_client: TestClient,
    auth_database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_connections = 0

    def checkout(*_args: object) -> None:
        nonlocal active_connections
        active_connections += 1

    def checkin(*_args: object) -> None:
        nonlocal active_connections
        active_connections -= 1

    event.listen(auth_database.engine, "checkout", checkout)
    event.listen(auth_database.engine, "checkin", checkin)

    def assert_released(
        _request: object, _email: str, _code: str | None, _purpose: str = "注册"
    ) -> None:
        assert active_connections == 0

    monkeypatch.setattr(
        identity_api,
        "_send_verification_email",
        assert_released,
    )

    response = auth_client.post(
        "/api/v1/auth/send-code",
        json={"email": "transaction@example.com"},
    )

    assert response.status_code == 200


def test_login_success_and_failure(
    auth_client: TestClient, auth_database: Database
) -> None:
    _seed_user(auth_database, "login@example.com", "Str0ng!Pass", ["student"])
    ok = auth_client.post(
        "/api/v1/auth/login",
        json={"email": "login@example.com", "password": "Str0ng!Pass"},
    )
    assert ok.status_code == 200
    assert ok.json()["access_token"].startswith("osa_")
    assert ok.json()["roles"] == ["student"]
    # 纯管理身份返回其角色码, 前端据此直达管理控制台(不再触碰学习侧端点)。
    _seed_user(auth_database, "root@example.com", "Str0ng!Pass", ["admin"])
    root = auth_client.post(
        "/api/v1/auth/login",
        json={"email": "root@example.com", "password": "Str0ng!Pass"},
    )
    assert root.status_code == 200
    assert root.json()["roles"] == ["admin"]
    bad = auth_client.post(
        "/api/v1/auth/login",
        json={"email": "login@example.com", "password": "wrongpassword"},
    )
    assert bad.status_code == 401
    assert bad.json()["detail"]["code"] == "invalid_email_or_password"


def test_password_hashing_and_verification_share_a_bounded_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    active = 0
    peak = 0
    lock = threading.Lock()
    barrier = threading.Barrier(8)

    def fake_scrypt(_password, **_kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            time.sleep(0.04)
            return bytes.fromhex("42" * 32)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(auth.hashlib, "scrypt", fake_scrypt)
    encoded = f"scrypt${2**17}$8$1$" + "24" * 16 + "$" + "42" * 32

    def password_operation(index: int):
        barrier.wait(timeout=5)
        return auth.hash_password("synthetic") if index % 2 == 0 else auth.verify_password(
            "synthetic", encoded,
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(password_operation, range(8)))
    assert all(value is True or str(value).startswith("scrypt$") for value in results)
    assert peak == 2


def test_shared_ip_login_window_keeps_per_ip_and_per_email_protection(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from os_agent_system.core import rate_limit

    class FixedMinute(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 6, 12, 0, tzinfo=UTC)

    monkeypatch.setattr(rate_limit, "datetime", FixedMinute)
    monkeypatch.setattr(auth, "perform_equivalent_password_work", lambda: None)
    responses = [auth_client.post(
        "/api/v1/auth/login",
        json={"email": f"synthetic-{index}@example.com", "password": "wrong-password"},
    ).status_code for index in range(61)]
    assert responses[:60] == [401] * 60
    assert responses[60] == 429


def test_shared_ip_change_does_not_weaken_login_per_email_limit(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from os_agent_system.core import rate_limit

    class FixedMinute(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 6, 12, 0, tzinfo=UTC)

    monkeypatch.setattr(rate_limit, "datetime", FixedMinute)
    monkeypatch.setattr(auth, "perform_equivalent_password_work", lambda: None)
    responses = [auth_client.post(
        "/api/v1/auth/login",
        json={"email": "synthetic@example.com", "password": "wrong-password"},
    ).status_code for _ in range(11)]
    assert responses[:10] == [401] * 10
    assert responses[10] == 429


def test_authenticated_session_reports_roles_for_pure_admin_reload(
    auth_client: TestClient,
    auth_database: Database,
) -> None:
    _seed_user(auth_database, "reload-admin@example.com", "Str0ng!Pass", ["admin"])
    login = auth_client.post(
        "/api/v1/auth/login",
        json={
            "email": "reload-admin@example.com",
            "password": "Str0ng!Pass",
        },
    )
    token = login.json()["access_token"]

    session = auth_client.get(
        "/api/v1/auth/session",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert session.status_code == 200
    assert session.json() == {
        "user_id": login.json()["user_id"],
        "email": "reload-admin@example.com",
        "roles": ["admin"],
    }


def test_logout_requires_auth(auth_client: TestClient) -> None:
    response = auth_client.post("/api/v1/auth/logout")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "authentication_required"


def test_grant_role_requires_auth(auth_client: TestClient, auth_database: Database) -> None:
    _seed_user(auth_database, "target@example.com", "Str0ng!Pass", ["student"])
    response = auth_client.post(
        "/api/v1/admin/roles/grant",
        json={
            "email": "target@example.com",
            "role": "teacher",
            "scope_type": "course",
            "scope_id": "course-x",
        },
    )
    # 无凭据: FastAPI 先经 bearer 认证 -> 401(认证优先于鉴权)
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "authentication_required"


def test_grant_role_non_admin_bearer_forbidden(
    auth_client: TestClient, auth_database: Database
) -> None:
    _seed_user(auth_database, "admin@example.com", "Str0ng!Pass", ["student"])
    login = auth_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "Str0ng!Pass"},
    )
    token = login.json()["access_token"]
    # 学生角色调用 grant 应 403
    response = auth_client.post(
        "/api/v1/admin/roles/grant",
        json={
            "email": "target@example.com",
            "role": "teacher",
            "scope_type": "course",
            "scope_id": "course-x",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "system_admin_required"


def test_grant_role_system_admin_ok(
    auth_client: TestClient, auth_database: Database
) -> None:
    # 造一个 system-scoped admin 用户 + 直接签发 token
    with auth_database.session_factory.begin() as session:
        course = session.scalar(select(Course).where(Course.code == "OS-PILOT"))
        admin = User(status="active")
        session.add(admin)
        session.flush()
        admin_role = Role(code="admin", name="管理员")
        session.add(admin_role)
        session.flush()
        session.add(
            UserRole(
                user_id=admin.id,
                role_id=admin_role.id,
                scope_type="system",
                scope_id=None,
            )
        )
        target = User(email="t@example.com", status="active")
        session.add(target)
        session.flush()
        session.add(
            Enrollment(user_id=target.id, course_id=course.id, status="active")
        )
        token = AccessToken(
            user_id=admin.id,
            label="admin-fixture",
            token_digest=auth.digest_access_token("osa_admin_token", TEST_PEPPER),
            status="active",
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        session.add(token)
    response = auth_client.post(
        "/api/v1/admin/roles/grant",
        json={
            "email": "t@example.com",
            "role": "teacher",
            "scope_type": "course",
            "scope_id": course.id,
        },
        headers={"Authorization": "Bearer osa_admin_token"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "teacher"
    assert body["scope_type"] == "course"
    with auth_database.session_factory() as session:
        assignment = session.scalar(
            select(UserRole)
            .join(Role, Role.id == UserRole.role_id)
            .where(UserRole.user_id == target.id, Role.code == "teacher")
        )
        assert assignment is not None


def test_grant_role_rejects_unknown_course_scope(
    auth_client: TestClient,
    auth_database: Database,
) -> None:
    with auth_database.session_factory.begin() as session:
        admin = User(status="active")
        target = User(email="unknown-course-target@example.com", status="active")
        admin_role = Role(code="admin", name="管理员")
        session.add_all([admin, target, admin_role])
        session.flush()
        session.add(
            UserRole(
                user_id=admin.id,
                role_id=admin_role.id,
                scope_type="system",
                scope_id=None,
            )
        )
        session.add(
            AccessToken(
                user_id=admin.id,
                label="admin-unknown-course",
                token_digest=auth.digest_access_token(
                    "osa_admin_unknown_course",
                    TEST_PEPPER,
                ),
                status="active",
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )

    response = auth_client.post(
        "/api/v1/admin/roles/grant",
        json={
            "email": "unknown-course-target@example.com",
            "role": "teacher",
            "scope_type": "course",
            "scope_id": "00000000-0000-4000-8000-000000000999",
        },
        headers={"Authorization": "Bearer osa_admin_unknown_course"},
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "course_scope_not_found"


def test_grant_role_rejects_course_scoped_admin(
    auth_client: TestClient,
    auth_database: Database,
) -> None:
    with auth_database.session_factory.begin() as session:
        course = session.scalar(select(Course).where(Course.code == "OS-PILOT"))
        assert course is not None
        admin = User(status="active")
        target = User(email="course-admin-target@example.com", status="active")
        admin_role = Role(code="admin", name="管理员")
        session.add_all([admin, target, admin_role])
        session.flush()
        session.add(
            UserRole(
                user_id=admin.id,
                role_id=admin_role.id,
                scope_type="system",
                scope_id=None,
            )
        )
        session.add(
            AccessToken(
                user_id=admin.id,
                label="admin-course-admin",
                token_digest=auth.digest_access_token(
                    "osa_admin_course_admin",
                    TEST_PEPPER,
                ),
                status="active",
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        course_id = course.id

    response = auth_client.post(
        "/api/v1/admin/roles/grant",
        json={
            "email": "course-admin-target@example.com",
            "role": "admin",
            "scope_type": "course",
            "scope_id": course_id,
        },
        headers={"Authorization": "Bearer osa_admin_course_admin"},
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == (
        "admin_role_requires_system_scope"
    )

def test_register_rejects_weak_password(auth_client: TestClient) -> None:
    for weak in ("alllower1!", "ALLUPPER1!", "NoDigits!!", "NoSpecial11A", "Sh0rt!a"):
        response = auth_client.post(
            "/api/v1/auth/register",
            json={
                "email": "weakpw@example.com",
                "email_code": "123456",
                "password": weak,
                "course_code": "OS-PILOT",
            },
        )
        assert response.status_code == 422, weak


def test_send_code_rate_limited_per_email(auth_client: TestClient) -> None:
    # 每邮箱 3 次/分钟: 第 4 次应被限流(而非继续走发信失败路径)。
    codes = []
    for _ in range(4):
        response = auth_client.post(
            "/api/v1/auth/send-code",
            json={"email": "ratelimit@example.com"},
        )
        codes.append(response.status_code)
    assert codes[:3] == [503, 503, 503]
    assert codes[3] == 429


def test_send_code_normalizes_invisible_characters(
    auth_client: TestClient,
) -> None:
    """网页复制常见脏输入(全角空格/零宽符/大小写)必须被净化, 不再 422。"""
    response = auth_client.post(
        "/api/v1/auth/send-code",
        json={"email": "\u200bProbe.Route@Test-Example.COM\u3000"},
    )
    # 净化后地址合法: 未配置 SMTP 时走 fail-closed 503, 但绝不再是 422。
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "auth_email_not_configured"


def test_register_wrong_code_does_not_burn_correct_code(
    auth_client: TestClient, auth_database: Database
) -> None:
    # 错误试码不得消耗掉正确的未用验证码。
    email = "noburn@example.com"
    _seed_code(auth_database, email)
    bad = auth_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "email_code": "000000",
            "password": "Str0ng!Pass",
            "course_code": "OS-PILOT",
        },
    )
    assert bad.status_code == 400
    good = auth_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "email_code": "123456",
            "password": "Str0ng!Pass",
            "course_code": "OS-PILOT",
        },
    )
    assert good.status_code == 200


def test_consume_verification_code_second_attempt_fails(
    auth_client: TestClient, auth_database: Database
) -> None:
    email = "twice@example.com"
    with auth_database.session_factory.begin() as session:
        code, _row = auth.emit_registration_code(
            session,
            email=email,
            ttl_minutes=15,
            code_pepper=TEST_PEPPER,
        )
    with auth_database.session_factory.begin() as session:
        assert auth.consume_verification_code(
            session,
            email=email,
            purpose="register",
            code=code,
            code_pepper=TEST_PEPPER,
        )
    with auth_database.session_factory.begin() as session:
        assert not auth.consume_verification_code(
            session,
            email=email,
            purpose="register",
            code=code,
            code_pepper=TEST_PEPPER,
        )


def test_verify_password_rejects_out_of_range_cost_params() -> None:
    encoded = f"scrypt${2**30}$8$1$00$00"
    assert not auth.verify_password("x", encoded)
    encoded_p = f"scrypt${1024}$8$4$00$00"
    assert not auth.verify_password("x", encoded_p)


def test_digest_verification_code_requires_a_server_secret() -> None:
    predictable = hashlib.sha256(b"a@x.com:123456").hexdigest()
    first = auth.digest_verification_code(
        "a@x.com",
        "123456",
        pepper="verification-pepper-a",
    )
    second = auth.digest_verification_code(
        "a@x.com",
        "123456",
        pepper="verification-pepper-b",
    )

    assert first != predictable
    assert first != second


def test_anonymous_subject_id_is_column_safe() -> None:
    from os_agent_system.core.rate_limit import _anonymous_subject_id

    long_key = "email:" + "a" * 200 + "@example.com"
    value = _anonymous_subject_id("auth-register", long_key)
    assert len(value) == 32
    assert _anonymous_subject_id("auth-register", "email:x@y.com") != (
        _anonymous_subject_id("auth-login", "email:x@y.com")
    )


def _mint_token(database: Database, email: str) -> str:

    pepper = TEST_PEPPER
    with database.session_factory.begin() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None
        _token, plaintext = auth.issue_login_access_token(
            session,
            user_id=user.id,
            ttl_hours=1,
            token_pepper=pepper,
            label="test-mint",
        )
    return plaintext


def test_change_password_full_flow(
    auth_client: TestClient, auth_database: Database
) -> None:
    email = "chpw@example.com"
    _seed_user(auth_database, email, "OldPass4!", ["student"])
    token = _mint_token(auth_database, email)
    headers = {"Authorization": f"Bearer {token}"}

    wrong = auth_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "WrongOld1!", "new_password": "N3w!Secret9"},
        headers=headers,
    )
    assert wrong.status_code == 400
    assert wrong.json()["detail"]["code"] == "current_password_mismatch"

    ok = auth_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "OldPass4!", "new_password": "N3w!Secret9"},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json() == {"changed": True}

    # 全部旧会话吊销
    from os_agent_system.modules.identity.models import AccessToken

    with auth_database.session_factory() as session:
        statuses = session.scalars(
            select(AccessToken.status).where(
                AccessToken.user_id == session.scalar(
                    select(User.id).where(User.email == email)
                )
            )
        ).all()
        assert statuses and set(statuses) <= {"revoked"}

    # 旧密码不可登录, 新密码可登录
    assert (
        auth_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "OldPass4!"},
        ).status_code
        == 401
    )
    relogin = auth_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "N3w!Secret9"},
    )
    assert relogin.status_code == 200


def test_change_password_rejects_weak_new_password(
    auth_client: TestClient, auth_database: Database
) -> None:
    _seed_user(auth_database, "weakpw@example.com", "OldPass4!", ["student"])
    token = _mint_token(auth_database, "weakpw@example.com")
    response = auth_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "OldPass4!", "new_password": "weakpass"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 422
    assert "detail" in response.text


def test_change_password_unavailable_for_legacy_account(
    auth_client: TestClient, auth_database: Database
) -> None:
    import sqlalchemy as sa

    with auth_database.session_factory.begin() as session:
        course = session.scalar(sa.select(Course).where(Course.code == "OS-PILOT"))
        role = session.scalar(sa.select(Role).where(Role.code == "student"))
        user = User(email="legacy@example.com", status="active")
        user.password_hash = None
        if hasattr(user, "password_hash"):
            pass
        session.add(user)
        session.flush()
        session.add(
            UserRole(user_id=user.id, role_id=role.id, scope_type="course", scope_id=course.id)
        )
    token = _mint_token(auth_database, "legacy@example.com")
    response = auth_client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "x", "new_password": "N3w!Secret9"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "password_change_not_available"


def test_password_reset_replaces_password_and_revokes_all_sessions(
    auth_client: TestClient, auth_database: Database
) -> None:
    email = "reset@example.com"
    _seed_user(auth_database, email, "OldPass4!", ["student"])
    old_token = _mint_token(auth_database, email)
    _seed_code(auth_database, email, code="654321", purpose="password_reset")

    reset = auth_client.post("/api/v1/auth/password-reset/confirm", json={
        "email": email, "email_code": "654321", "new_password": "N3w!Secret9",
    })
    assert reset.status_code == 200
    assert reset.json() == {"reset": True}
    assert auth_client.get(
        "/api/v1/auth/session", headers={"Authorization": f"Bearer {old_token}"}
    ).status_code == 401
    assert auth_client.post("/api/v1/auth/login", json={
        "email": email, "password": "OldPass4!",
    }).status_code == 401
    assert auth_client.post("/api/v1/auth/login", json={
        "email": email, "password": "N3w!Secret9",
    }).status_code == 200
    repeat = auth_client.post("/api/v1/auth/password-reset/confirm", json={
        "email": email, "email_code": "654321", "new_password": "Other9!Pass",
    })
    assert repeat.status_code == 400
    assert repeat.json()["detail"]["code"] == "invalid_or_expired_verification_code"


def test_password_reset_code_is_neutral_for_unknown_email(
    auth_client: TestClient,
    auth_database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_user(auth_database, "known-reset@example.com", "Str0ng!Pass", ["student"])
    deliveries: list[tuple[str, str | None, str]] = []
    monkeypatch.setattr(
        identity_api,
        "_send_verification_email",
        lambda _request, email, code, purpose="注册": deliveries.append((email, code, purpose)),
    )
    known = auth_client.post(
        "/api/v1/auth/password-reset/send-code", json={"email": "known-reset@example.com"}
    )
    unknown = auth_client.post(
        "/api/v1/auth/password-reset/send-code", json={"email": "unknown-reset@example.com"}
    )
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json() == {"sent": True}
    assert deliveries == [
        ("known-reset@example.com", deliveries[0][1], "密码重置"),
        ("unknown-reset@example.com", None, "密码重置"),
    ]
    assert deliveries[0][1] is not None
    with auth_database.session_factory() as session:
        rows = session.scalars(select(EmailVerificationCode).where(
            EmailVerificationCode.purpose == "password_reset"
        )).all()
        assert len(rows) == 1 and rows[0].email == "known-reset@example.com"


def test_password_reset_send_failure_is_neutral_for_unknown_email(
    auth_client: TestClient,
    auth_database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_user(auth_database, "known-failure@example.com", "Str0ng!Pass", ["student"])
    monkeypatch.setattr(
        identity_api,
        "_send_verification_email",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("smtp unavailable")),
    )
    known = auth_client.post(
        "/api/v1/auth/password-reset/send-code", json={"email": "known-failure@example.com"}
    )
    unknown = auth_client.post(
        "/api/v1/auth/password-reset/send-code", json={"email": "unknown-failure@example.com"}
    )
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json() == {"sent": True}
    with auth_database.session_factory() as session:
        rows = session.scalars(select(EmailVerificationCode).where(
            EmailVerificationCode.purpose == "password_reset"
        )).all()
        assert len(rows) == 1
        assert rows[0].delivery_status == "failed"
        assert rows[0].used_at is not None
