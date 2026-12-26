"""Use the project's disposable, socket-only learning-product PG cluster."""

from __future__ import annotations

import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, current_thread
from uuid import uuid4

import pytest
from conftest import (
    FIXTURE_CONSENT_DOCUMENT,
    FIXTURE_CONSENT_POLICY_SHA256,
    FIXTURE_PEPPER,
    FIXTURE_TOKEN,
)
from fastapi import Request
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event, select, text

from os_agent_system import main
from os_agent_system.core import rate_limit
from os_agent_system.core.config import Settings
from os_agent_system.core.security import ShortLivedCurrentPrincipal
from os_agent_system.modules.audit.models import AuditEvent
from os_agent_system.modules.content.models import User
from os_agent_system.modules.identity.models import RateLimitWindow
from os_agent_system.modules.learning.models import LearningEvent


@pytest.fixture
def database():
    if not os.environ.get("LEARNING_PRODUCT_PG_SOCKET"):
        pytest.skip("requires owned lesson PostgreSQL cluster")
    from scripts.learning_product.pg_fixture import owned_database

    fixture = owned_database()
    admin = next(fixture)
    try:
        # Only in the new empty fixture. The identity functions already exist.
        with admin.engine.begin() as conn:
            conn.exec_driver_sql("""
                GRANT SELECT ON roles, user_roles, courses, enrollments, content_versions,
                    course_path_content_bindings, knowledge_points, learning_stages,
                    learning_stage_knowledge_points, stage_blueprints, pilot_consent_events,
                    data_deletion_requests, learning_events, learning_paths,
                    content_review_qa_authorizations, rate_limit_windows TO os_agent_runtime;
                GRANT SELECT (id, status, deleted_at) ON users TO os_agent_runtime;
                GRANT INSERT ON learning_events, learning_paths, audit_events,
                    rate_limit_windows TO os_agent_runtime;
                GRANT UPDATE (request_count) ON rate_limit_windows TO os_agent_runtime;
                GRANT UPDATE (payload) ON learning_events TO os_agent_runtime;
                GRANT UPDATE (target, ordered_stage_source_ids, last_position,
                    current_stage_source_id,
                    current_knowledge_point_source_id, updated_at) ON learning_paths
                    TO os_agent_runtime
            """)
        yield admin
    finally:
        fixture.close()


@pytest.mark.parametrize("timeout", [False, True], ids=["commit", "lock_timeout"])
def test_position_and_denial(database, seeded_ids, tmp_path: Path, monkeypatch, timeout):
    # Seed 59, synchronize authenticated reads so #61 can arrive after #60
    # locks users. Neither a live identity nor a model gateway is involved.
    minute = datetime.now(UTC).replace(second=0, microsecond=0)

    class Clock:
        @staticmethod
        def now(tz):
            return minute

    monkeypatch.setattr(rate_limit, "datetime", Clock)
    with database.session_factory.begin() as session:
        uid = session.scalars(select(User.id)).one()
        session.add(
            RateLimitWindow(
                subject_id=uid, scope="learning", window_started_at=minute, request_count=59
            )
        )
    consent = tmp_path / "notice.md"
    consent.write_text(FIXTURE_CONSENT_DOCUMENT)
    url = database.engine.url.update_query_dict({"options": "-c role=os_agent_runtime"})
    settings = Settings(
        environment="test",
        database_url=str(url),
        model_provider="disabled",
        auth_token_pepper=SecretStr(FIXTURE_PEPPER),
        api_rate_limit_per_minute=60,
        pilot_consent_document_file=consent,
        pilot_consent_policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        beginner_stage_source_ids=["STG-01-1"],
    )
    app = main.create_runtime_app(settings=settings)
    engine = app.state.database.engine
    with engine.connect() as c:
        assert c.scalar(text("select current_user")) == "os_agent_runtime"
        assert c.scalar(text("show idle_in_transaction_session_timeout")) == "30s"
        assert c.scalar(text("show lock_timeout")) == "10s"
    assert engine.pool.timeout() == 5
    authorized, held, release = Event(), Event(), Event()
    workers = []

    @app.get("/fixture/short-read")
    def read(request: Request, principal: ShortLivedCurrentPrincipal):
        authorized.set()
        assert held.wait(8)
        rate_limit.enforce_short_lived_learning_rate_limit(request, principal)
        pytest.fail("the 61st request escaped throttling")

    @event.listens_for(engine, "after_cursor_execute")
    def coordinate(conn, cursor, statement, params, context, many):
        if statement.startswith("RELEASE SAVEPOINT") and not held.is_set():
            held.set()
            assert release.wait(12)
        if statement.startswith("INSERT INTO audit_events"):
            workers.append(current_thread().name)

    request_key = f"position:{uuid4()}:1"
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=3) as pool:
        client.headers["Authorization"] = "Bearer " + FIXTURE_TOKEN
        pending = pool.submit(client.get, "/fixture/short-read")
        assert authorized.wait(4)
        position = pool.submit(
            client.put,
            "/api/v1/learning/position",
            json={
                **seeded_ids,
                "stage_source_id": "STG-01-1",
                "path_type": "beginner",
                "knowledge_point_source_id": "KP-01-001",
                "client_event_id": request_key,
            },
        )
        try:
            assert held.wait(4), position.result().status_code
            start = time.monotonic()
            with database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                while not c.scalar(
                    text("""
                    SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                      AND wait_event_type='Lock' AND query ILIKE 'INSERT INTO audit_events%'
                      AND cardinality(pg_blocking_pids(pid))>0)
                """)
                ):
                    assert time.monotonic() - start < 2
                    time.sleep(0.015)
            for path in ["/health/live", "/health/ready"]:
                assert pool.submit(client.get, path).result(timeout=1).status_code == 200
            assert not pending.done()
            if timeout:
                denied = pending.result(timeout=5)
                assert 2.8 < time.monotonic() - start < 5
        finally:
            release.set()
        assert position.result(timeout=3).status_code == 200
        denied = pending.result(timeout=3)
        assert denied.status_code == 429
        assert denied.headers["Retry-After"] == "60"
        with database.session_factory() as s:
            assert s.scalar(select(LearningEvent.id).filter_by(client_event_id=request_key))
            row = s.scalar(select(AuditEvent).filter_by(request_id=denied.headers["X-Request-ID"]))
            assert (row is None) == timeout
            if row:
                assert row.action == "http_access_denied" and row.outcome == "429"
                assert row.actor_user_id == uid
                assert workers[-1].startswith("denial-audit")
            assert s.scalar(select(RateLimitWindow.request_count).filter_by(scope="learning")) == 61
            assert (
                s.scalar(
                    text("""SELECT count(*) FROM pg_stat_activity
                WHERE datname=current_database() AND pid<>pg_backend_pid()
                AND (state LIKE 'idle in transaction%' OR wait_event_type='Lock')""")
                )
                == 0
            )
        assert client.get("/health/ready").status_code == 200


def test_bounded_backlog():
    async def check():
        service = main._DenialAudits()
        gate = Event()
        try:
            jobs = [asyncio.create_task(service.persist(lambda: gate.wait(4))) for _ in range(12)]
            await asyncio.sleep(0)
            with pytest.raises(RuntimeError, match="queue full"):
                await service.persist(lambda: None)
            gate.set()
            await asyncio.gather(*jobs)
            await service.persist(lambda: None)
        finally:
            gate.set()
            service.executor.shutdown()

    asyncio.run(check())
