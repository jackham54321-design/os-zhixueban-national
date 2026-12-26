"""Real two-connection tests, only in a private disposable PostgreSQL cluster."""

from __future__ import annotations

import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_content_approval_postgres_boundary import _approval_file

from os_agent_system.core.database import Base
from os_agent_system.modules.content.access import (
    PreviewBindingBlocked,
    bind_course_current_teacher_review,
)
from os_agent_system.modules.content.approval import apply_teacher_approval
from os_agent_system.modules.content.materialization import content_materialization_sha256
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    KnowledgePoint,
    Role,
    User,
    UserRole,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def concurrent_engine():
    url = os.environ.get("OS_AGENT_CONTENT_CONCURRENCY_TEST_URL")
    if not url:
        pytest.skip("OS_AGENT_CONTENT_CONCURRENCY_TEST_URL requires a private temporary cluster")
    parsed = make_url(url)
    socket = parsed.query.get("host", "")
    assert isinstance(socket, str) and socket.startswith("/tmp/os-content-pg.")
    engine = create_engine(url, connect_args={"options": "-c statement_timeout=15000"})
    with engine.begin() as c:
        assert c.scalar(text("SHOW listen_addresses")) == ""
        assert c.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")) == 0
        Base.metadata.create_all(c)
        c.exec_driver_sql("CREATE TABLE alembic_version(version_num varchar(32) PRIMARY KEY)")
        c.exec_driver_sql("INSERT INTO alembic_version VALUES ('b6d8e2f4a901')")
    subprocess.run(
        [
            "psql",
            "-X",
            "-v",
            "ON_ERROR_STOP=1",
            "-h",
            socket,
            "-p",
            str(parsed.query["port"]),
            "-d",
            str(parsed.database),
            "-f",
            str(ROOT / "infra/postgres/least-privilege.sql"),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    yield engine
    engine.dispose()


@pytest.fixture
def concurrent_candidate(concurrent_engine, tmp_path):
    engine = concurrent_engine
    with Session(engine) as db, db.begin():
        suffix = uuid4().hex
        admin = User(external_subject="admin-" + suffix)
        teacher = User(external_subject="teacher-" + suffix)
        course = Course(code=suffix, title="Concurrency fixture")
        roles = {}
        for code in ("admin", "teacher"):
            role = db.query(Role).filter_by(code=code).first()
            if role is None:
                role = Role(code=code, name=code)
                db.add(role)
            roles[code] = role
        version = ContentVersion(
            label=suffix,
            workbook_sha256=suffix * 2,
            assets_sha256="b" * 64,
            source_workbook="fixture",
            source_assets="fixture",
            status="staging",
            validation_status="ready",
            teacher_approved=False,
            validation_report={
                "gates": {"source_integrity": "passed", "teacher_parameters": "passed"}
            },
        )
        db.add_all([admin, teacher, course, version])
        db.flush()
        point = KnowledgePoint(
            content_version_id=version.id,
            source_id="fixture-point",
            chapter_order=1,
            chapter="Fixture",
            node_type="knowledge_point",
            name="Before edit",
            review_status="approved",
        )
        db.add_all(
            [
                point,
                UserRole(user_id=admin.id, role_id=roles["admin"].id, scope_type="system"),
                UserRole(
                    user_id=teacher.id,
                    role_id=roles["teacher"].id,
                    scope_type="course",
                    scope_id=course.id,
                ),
            ]
        )
        db.flush()
        version.materialization_sha256 = content_materialization_sha256(db, version.id)
        db.flush()
        path = _approval_file(tmp_path, version, course.id, teacher.id)
        result = (engine, admin.id, teacher.id, course.id, version.id, point.id, path)
    return result


def _bind(db, candidate):
    _, admin, _, course, version, _, _ = candidate
    db.execute(text("SET LOCAL ROLE os_agent_content_review"))
    return bind_course_current_teacher_review(
        db,
        course_id=course,
        content_version_id=version,
        actor_user_id=admin,
        request_id="bind-" + version[:24],
    )


def _approve(db, candidate):
    _, _, teacher, _, version, _, path = candidate
    db.execute(text("SET LOCAL ROLE os_agent_content_approval"))
    return apply_teacher_approval(
        db, path, teacher_user_id=teacher, request_id="approve-" + version[:24]
    )


def _wait_for_lock(engine, tag):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with engine.connect() as c:
            if c.scalar(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE application_name=:tag AND wait_event_type='Lock'"
                ),
                {"tag": tag},
            ):
                return
        time.sleep(0.02)
    pytest.fail("second connection never reached the expected PostgreSQL lock")


def test_edit_finishing_before_bind_invalidates_the_old_digest(concurrent_candidate):
    candidate = concurrent_candidate
    engine, _, _, _, version, point, _ = candidate
    with engine.connect() as first, ThreadPoolExecutor(max_workers=1) as pool:
        tx = first.begin()
        first.execute(text("SET LOCAL ROLE os_agent_content"))
        first.execute(
            text("UPDATE public.knowledge_points SET name='Edited' WHERE id=:id"), {"id": point}
        )

        def attempt():
            with Session(engine) as db, db.begin():
                db.execute(text("SET LOCAL application_name='concurrent-bind'"))
                return _bind(db, candidate)

        future = pool.submit(attempt)
        try:
            _wait_for_lock(engine, "concurrent-bind")
        finally:
            tx.commit()
        with pytest.raises(PreviewBindingBlocked) as error:
            future.result(timeout=10)
        assert error.value.blockers[0].code == "content_materialization_mismatch"
    with engine.connect() as c:
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM course_path_content_bindings WHERE content_version_id=:v"
                ),
                {"v": version},
            )
            == 0
        )


def test_simultaneous_approval_replays_once_and_blocked_edit_stays_blocked(concurrent_candidate):
    candidate = concurrent_candidate
    engine, _, _, _, version, point, _ = candidate
    with Session(engine) as db, db.begin():
        _bind(db, candidate)
    with Session(engine) as first, ThreadPoolExecutor(max_workers=2) as pool:
        tx = first.begin()
        _approve(first, candidate)

        def repeat():
            with Session(engine) as db, db.begin():
                db.execute(text("SET LOCAL application_name='concurrent-approve'"))
                return _approve(db, candidate)

        def edit():
            with engine.begin() as c:
                c.execute(text("SET LOCAL ROLE os_agent_content"))
                c.execute(text("SET LOCAL application_name='concurrent-edit'"))
                c.execute(
                    text("UPDATE public.knowledge_points SET name='Forbidden' WHERE id=:id"),
                    {"id": point},
                )

        replay = pool.submit(repeat)
        writer = pool.submit(edit)
        try:
            _wait_for_lock(engine, "concurrent-approve")
            _wait_for_lock(engine, "concurrent-edit")
        finally:
            tx.commit()
        assert replay.result(timeout=10).teacher_approved
        with pytest.raises(DBAPIError) as denied:
            writer.result(timeout=10)
        assert denied.value.orig.sqlstate == "42501"
    with engine.connect() as c:
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM audit_events "
                    "WHERE resource_id=:v AND action='content.teacher_approved'"
                ),
                {"v": version},
            )
            == 1
        )
        assert (
            c.scalar(text("SELECT name FROM knowledge_points WHERE id=:id"), {"id": point})
            == "Before edit"
        )
