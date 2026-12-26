"""Two-connection tests; retain synthetic fixtures in an explicit private test DB."""

from __future__ import annotations

import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from queue import Queue
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from test_course_current_release_postgres import (
    APPROVAL,
    BOUNDARY,
    IDENTITY,
    LEAST_PRIVILEGE,
    MATERIALIZATION,
    _sql,
)
from test_release_prepared_adapters_postgres import execute, prepare

from os_agent_system.core.database import Base
from os_agent_system.modules import models as _models  # noqa: F401
from os_agent_system.modules.content.materialization import content_materialization_sha256
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.release.database_api import ReleaseDatabaseError, TransitionRequest


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


@pytest.fixture(scope="module")
def committed_engine():
    url = os.environ.get("OS_AGENT_RELEASE_CONCURRENCY_TEST_URL")
    if not url:
        pytest.skip("explicit empty private concurrency database required")
    engine = create_engine(url)
    assert str(engine.url.query.get("host", "")).startswith("/tmp/")
    with engine.begin() as connection:
        assert connection.scalar(text("SHOW listen_addresses")) == ""
        assert (
            connection.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")) == 0
        )
        Base.metadata.create_all(connection)
        connection.exec_driver_sql("CREATE TABLE alembic_version (version_num varchar(32))")
        with connection.connection.driver_connection.cursor() as cursor:
            prefix, remainder = Path(LEAST_PRIVILEGE).read_text().split("SELECT format(", 1)
            connect_query, remainder = remainder.split("\\gexec", 1)
            cursor.execute(prefix.replace("\\set ON_ERROR_STOP on", ""))
            cursor.execute("SELECT format(" + connect_query)
            cursor.execute(cursor.fetchone()[0])
            cursor.execute(remainder.split("\\ir ", 1)[0])
            for file in (APPROVAL, MATERIALIZATION, BOUNDARY, IDENTITY):
                cursor.execute(_sql(file))
    yield engine
    engine.dispose()  # Synthetic database is retained, never dropped or truncated.


@pytest.fixture
def prepared_case(committed_engine):
    suffix = str(uuid4())
    with Session(committed_engine, expire_on_commit=False) as db, db.begin():
        role = db.scalar(select(Role).where(Role.code == "admin"))
        if role is None:
            role = Role(code="admin", name="Fixture admin")
            db.add(role)
        admin = User(external_subject="concurrency-" + suffix)
        course = Course(code=suffix, title="Concurrency fixture")
        old, new = [
            ContentVersion(
                label=label + suffix,
                workbook_sha256=sha(label + suffix),
                assets_sha256=sha(suffix),
                source_workbook="fixture",
                source_assets="fixture",
                status=lifecycle,
                validation_status="ready",
                teacher_approved=False,
                validation_report={
                    "gates": {"source_integrity": "passed", "teacher_parameters": "passed"}
                },
            )
            for label, lifecycle in (("old", "published"), ("new", "staging"))
        ]
        db.add_all([admin, course, old, new])
        db.flush()
        db.add(UserRole(user_id=admin.id, role_id=role.id, scope_type="system"))
        for version in (old, new):
            version.materialization_sha256 = content_materialization_sha256(db, version.id)
        course.current_content_version_id = old.id
        active, draft = [
            CoursePathContentBinding(
                course_id=course.id,
                path_type="course_current",
                content_version_id=version.id,
                status=status,
                bound_by_user_id=admin.id,
            )
            for version, status in ((old, "active"), (new, "draft"))
        ]
        db.add_all([active, draft])
        db.flush()
        request = TransitionRequest(
            "disable_course_current",
            "disable-" + suffix,
            course.id,
            old.id,
            active.id,
            draft.id,
            old.id,
            new.id,
            new.workbook_sha256,
            new.assets_sha256,
            new.materialization_sha256,
            None,
            sha("disable" + suffix),
            sha("target" + suffix),
            datetime.now(UTC) + timedelta(minutes=5),
            None,
            str(uuid4()),
        )
        disable = prepare(db, admin.id, request)
        positive = prepare(
            db,
            admin.id,
            replace(
                request,
                operation="publish_course_current",
                release_id="publish-" + suffix,
                authorization_sha256=sha("publish" + suffix),
                request_id=str(uuid4()),
                paired_prepared_id=disable["prepared_id"],
            ),
        )
    return request, positive


def wait_for_lock(engine, pid):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with engine.connect() as probe:
            if (
                probe.scalar(
                    text("SELECT wait_event_type FROM pg_stat_activity WHERE pid=:pid"),
                    {"pid": pid},
                )
                == "Lock"
            ):
                return
        time.sleep(0.02)
    raise AssertionError("second PostgreSQL connection did not actually wait for the lock")


def execute_as_login(engine, receipt, event_id, ready):
    with engine.connect() as connection:
        connection.execute(text("SET SESSION AUTHORIZATION os_agent_release"))
        connection.commit()
        try:
            with Session(bind=connection) as db, db.begin():
                assert db.scalar(text("SELECT current_setting('role')")) == "none"
                ready.put(db.scalar(text("SELECT pg_backend_pid()")))
                # Do not SET ROLE: exercise the actual-login branch of the SQL boundary.
                from os_agent_system.modules.release.database_api import execute_transition

                return execute_transition(
                    db,
                    prepared_id=receipt["prepared_id"],
                    receipt_sha256=receipt["receipt_sha256"],
                    request_id=event_id,
                )
        finally:
            connection.execute(text("RESET SESSION AUTHORIZATION"))
            connection.commit()


def test_two_connections_consume_one_publication(committed_engine, prepared_case):
    _request, positive = prepared_case
    event_id = str(uuid4())
    ready = Queue()
    with Session(committed_engine) as first, ThreadPoolExecutor(max_workers=1) as pool:
        transaction = first.begin()
        result = execute(first, positive, event_id)
        future = pool.submit(execute_as_login, committed_engine, positive, event_id, ready)
        try:
            wait_for_lock(committed_engine, ready.get(timeout=5))
        finally:
            transaction.commit()
        replay = future.result(timeout=5)
    assert result["replayed"] is False and replay["replayed"] is True
    assert result["binding_id"] == replay["binding_id"]
    with committed_engine.connect() as connection:
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM release_consumptions WHERE prepared_authorization_id=:id"
                ),
                {"id": positive["prepared_id"]},
            )
            == 1
        )


@pytest.mark.parametrize("drift", ["course_inactive", "expiry"])
def test_waiting_execute_rechecks_current_state_after_lock(committed_engine, prepared_case, drift):
    request, positive = prepared_case
    ready = Queue()
    with committed_engine.connect() as holder, ThreadPoolExecutor(max_workers=1) as pool:
        lock_transaction = holder.begin()
        holder.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
            {
                "key": "os-agent:learning-path-authority:" + request.course_id + ":course_current",
            },
        )
        future = pool.submit(execute_as_login, committed_engine, positive, str(uuid4()), ready)
        try:
            wait_for_lock(committed_engine, ready.get(timeout=5))
            with committed_engine.begin() as changer:
                if drift == "course_inactive":
                    changer.execute(
                        text("UPDATE courses SET status='inactive' WHERE id=:id"),
                        {"id": request.course_id},
                    )
                else:
                    changer.execute(
                        text(
                            "UPDATE release_prepared_authorizations "
                            "SET expires_at=clock_timestamp()-INTERVAL '1 minute' WHERE id=:id"
                        ),
                        {"id": positive["prepared_id"]},
                    )
        finally:
            lock_transaction.commit()
        with pytest.raises(ReleaseDatabaseError) as error:
            future.result(timeout=5)
        expected = "course_unavailable" if drift == "course_inactive" else "expired"
        assert error.value.code == "release_execute_" + expected
    with committed_engine.connect() as connection:
        assert (
            connection.scalar(
                text("SELECT current_content_version_id FROM courses WHERE id=:id"),
                {"id": request.course_id},
            )
            == request.source_content_version_id
        )
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM release_consumptions WHERE prepared_authorization_id=:id"
                ),
                {"id": positive["prepared_id"]},
            )
            == 0
        )
