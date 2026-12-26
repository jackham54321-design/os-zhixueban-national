import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event, select
from sqlalchemy.engine import make_url

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.core.security import digest_access_token
from os_agent_system.main import create_identity_app
from os_agent_system.modules.content.models import Role, User, UserRole
from os_agent_system.modules.identity import api
from os_agent_system.modules.identity.models import AccessToken


def test_two_admin_requests_do_not_hold_subject_locks_before_grant_mutex(monkeypatch):
    raw = os.environ.get("OS_AGENT_POSTGRES_TEST_URL")
    if raw is None:
        pytest.skip("owned PostgreSQL fixture required")
    url = make_url(raw)
    if not str(url.query.get("host", "")).startswith("/tmp/os-fix-pg-"):
        pytest.skip("requires fresh owned os-fix-pg fixture")
    owner = Database(url)
    pepper = "synthetic-grant-fixture-pepper-0123456789"
    tokens = [f"synthetic-{uuid4().hex}" for _ in range(2)]
    emails = [f"grant-{uuid4().hex}@example.invalid" for _ in range(2)]
    with owner.session_factory.begin() as db:
        admin = db.scalar(select(Role).where(Role.code == "admin"))
        for email, token in zip(emails, tokens, strict=True):
            user = User(email=email)
            db.add(user)
            db.flush()
            db.add_all([UserRole(user_id=user.id, role_id=admin.id, scope_type="system"),
                AccessToken(user_id=user.id, label="synthetic-concurrency",
                            token_digest=digest_access_token(token, pepper),
                            expires_at=datetime.now(UTC) + timedelta(hours=1))])
    runtime = Database(url)
    @event.listens_for(runtime.engine, "begin")
    def role(connection):
        connection.exec_driver_sql("SET LOCAL ROLE os_agent_identity")
        connection.exec_driver_sql("SET LOCAL statement_timeout='8s'")
    barrier = Barrier(2)
    check_admin = api._require_system_admin
    def synchronized(principal):
        check_admin(principal)
        barrier.wait(timeout=5)
    monkeypatch.setattr(api, "_require_system_admin", synchronized)
    settings = Settings(_env_file=None, environment="test",
        database_url=url.render_as_string(), model_provider="disabled",
        auth_token_pepper=SecretStr(pepper))
    try:
        with TestClient(create_identity_app(settings=settings, database=runtime)) as client:
            def grant(index):
                return client.post("/api/v1/admin/roles/grant",
                    headers={"Authorization": f"Bearer {tokens[index]}"},
                    json={"email": emails[1-index], "role": "admin", "scope_type": "system"})
            with ThreadPoolExecutor(max_workers=2) as executor:
                responses = list(executor.map(grant, (0, 1)))
            assert [r.status_code for r in responses] == [200, 200]
    finally:
        runtime.engine.dispose()
        owner.engine.dispose()
