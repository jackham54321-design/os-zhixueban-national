from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from os_agent_system.core.database import Database
from os_agent_system.modules.content.access import acquire_learning_path_authority_lock

POSTGRES_TEST_URL_ENV = "OS_AGENT_POSTGRES_TEST_URL"


def _release_role_url(admin_url: str) -> str:
    return str(
        make_url(admin_url).update_query_dict(
            {"options": "-c role=os_agent_release"}
        )
    )


def test_postgres_course_current_lock_is_shared_by_beginner_and_final_review() -> None:
    admin_url = os.environ.get(POSTGRES_TEST_URL_ENV)
    if not admin_url:
        pytest.skip(f"{POSTGRES_TEST_URL_ENV} is not configured")
    database = Database(admin_url)
    second_acquired = Event()

    def acquire_as_final_review() -> None:
        with database.session_factory.begin() as session:
            acquire_learning_path_authority_lock(
                session,
                course_id="authority-lock-contract",
                path_type="final_review",
            )
            second_acquired.set()

    executor = ThreadPoolExecutor(max_workers=1)
    try:
        with database.session_factory.begin() as session:
            acquire_learning_path_authority_lock(
                session,
                course_id="authority-lock-contract",
                path_type="beginner",
            )
            future = executor.submit(acquire_as_final_review)
            assert not second_acquired.wait(timeout=0.25)
        assert second_acquired.wait(timeout=5)
        future.result(timeout=5)
    finally:
        executor.shutdown(wait=True)
        database.engine.dispose()


def test_student_shared_locks_allow_each_other_but_block_publication() -> None:
    admin_url = os.environ.get(POSTGRES_TEST_URL_ENV)
    if not admin_url:
        pytest.skip(f"{POSTGRES_TEST_URL_ENV} is not configured")
    database = Database(admin_url)
    second_acquired = Event()
    release_second = Event()
    publisher_acquired = Event()

    def other_student() -> None:
        with database.session_factory.begin() as session:
            acquire_learning_path_authority_lock(
                session, course_id="shared-student-contract", path_type="final_review", shared=True
            )
            second_acquired.set()
            assert release_second.wait(timeout=5)

    def publisher() -> None:
        with database.session_factory.begin() as session:
            acquire_learning_path_authority_lock(
                session, course_id="shared-student-contract", path_type="beginner"
            )
            publisher_acquired.set()

    executor = ThreadPoolExecutor(max_workers=2)
    try:
        with database.session_factory.begin() as session:
            acquire_learning_path_authority_lock(
                session, course_id="shared-student-contract", path_type="beginner", shared=True
            )
            other = executor.submit(other_student)
            assert second_acquired.wait(timeout=5)
            publishing = executor.submit(publisher)
            assert not publisher_acquired.wait(timeout=0.25)
            release_second.set()
            other.result(timeout=5)
            assert not publisher_acquired.wait(timeout=0.25)
        assert publisher_acquired.wait(timeout=5)
        publishing.result(timeout=5)
    finally:
        release_second.set()
        executor.shutdown(wait=True)
        database.engine.dispose()


def test_release_role_is_read_only_for_review_only_pilot() -> None:
    admin_url = os.environ.get(POSTGRES_TEST_URL_ENV)
    if not admin_url:
        pytest.skip(f"{POSTGRES_TEST_URL_ENV} is not configured")
    release_database = Database(_release_role_url(admin_url))
    with release_database.session_factory.begin() as session:
        session.execute(text("SELECT id FROM content_versions LIMIT 1"))

    with (
        pytest.raises(DBAPIError) as update_error,
        release_database.session_factory.begin() as session,
    ):
        session.execute(
            text("UPDATE content_versions SET status = status WHERE false")
        )
    assert getattr(update_error.value.orig, "sqlstate", None) == "42501"

    with (
        pytest.raises(DBAPIError) as binding_error,
        release_database.session_factory.begin() as session,
    ):
        session.execute(
            text(
                "UPDATE course_path_content_bindings "
                "SET status = status WHERE false"
            )
        )
    assert getattr(binding_error.value.orig, "sqlstate", None) == "42501"
    release_database.engine.dispose()
