from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg import Error as PsycopgError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from os_agent_system.core.database import Base
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.content.access import (
    PreviewBindingBlocked,
    bind_course_current_teacher_review,
    bind_course_path_teacher_review,
)
from os_agent_system.modules.content.approval import ContentApprovalBlocked, apply_teacher_approval
from os_agent_system.modules.content.cli import build_parser
from os_agent_system.modules.content.database_api import (
    ContentDatabaseError,
    approve_content_version,
    bind_course_current_review,
)
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.materialization import content_materialization_sha256
from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    LearningStage,
    Role,
    User,
    UserRole,
)
from os_agent_system.modules.learning.course_current_authority import (
    resolve_course_current_authority,
)
from os_agent_system.modules.learning.school_final_sources import school_final_pool_quarantined

SQL = Path(__file__).resolve().parents[2] / "infra/postgres/content-approval-boundary.sql"


@pytest.fixture(scope="module")
def installed_connection(request: pytest.FixtureRequest):
    url = os.environ.get("OS_AGENT_CONTENT_BOUNDARY_TEST_URL")
    if not url:
        pytest.skip("OS_AGENT_CONTENT_BOUNDARY_TEST_URL must name an empty local test database")
    engine = create_engine(url)
    request.addfinalizer(engine.dispose)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            # Do not install roles or schema permanently or touch an existing dataset.
            assert (
                connection.scalar(
                    text("SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname='public'")
                )
                == 0
            ), "content-boundary tests require an empty dedicated database"
            Base.metadata.create_all(connection)
            connection.exec_driver_sql(
                "CREATE TABLE public.alembic_version (version_num varchar(32) PRIMARY KEY)"
            )
            connection.exec_driver_sql("INSERT INTO public.alembic_version VALUES ('b6d8e2f4a901')")
            with connection.connection.driver_connection.cursor() as cursor:
                # Replay the actual psql contract; only CONNECT's \gexec is
                # materialized here. All role/DDL/DML effects remain rollback-only.
                privilege = SQL.with_name("least-privilege.sql").read_text()
                prefix, remainder = privilege.split("SELECT format(", 1)
                connect_query, remainder = remainder.split("\\gexec", 1)
                cursor.execute(prefix.replace("\\set ON_ERROR_STOP on", ""))
                cursor.execute("SELECT format(" + connect_query)
                cursor.execute(cursor.fetchone()[0])
                cursor.execute(remainder.split("\\ir ", 1)[0])
                cursor.execute(SQL.read_text())
                cursor.execute(SQL.with_name("content-materialization.sql").read_text())
                cursor.execute(
                    SQL.with_name("course-current-release-boundary.sql").read_text()
                    .replace("\\set ON_ERROR_STOP on", "")
                )
                cursor.execute(SQL.with_name("identity-boundary.sql").read_text())
            yield connection
        finally:
            transaction.rollback()


@pytest.fixture
def boundary(installed_connection):
    connection = installed_connection
    savepoint = connection.begin_nested()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        admin = User(external_subject="test-admin")
        other = User(external_subject="test-other")
        role = Role(code="admin", name="admin")
        course = Course(code="COURSE", title="Test course")
        course2 = Course(code="OTHER", title="Other course")
        version = ContentVersion(
            label="original-test",
            workbook_sha256="a" * 64,
            assets_sha256="b" * 64,
            source_workbook="fixture.xlsx",
            source_assets="fixture-assets",
            status="staging",
            validation_status="ready",
            teacher_approved=False,
            validation_report={
                "gates": {"source_integrity": "passed", "teacher_parameters": "passed"}
            },
        )
        session.add_all([admin, other, role, course, course2, version])
        session.flush()
        session.add(UserRole(user_id=admin.id, role_id=role.id, scope_type="system"))
        session.flush()
        version.materialization_sha256 = content_materialization_sha256(session, version.id)
        session.flush()
        yield session, connection, admin, other, course, course2, version
    finally:
        session.close()
        savepoint.rollback()


def args_for(boundary):
    _, _, admin, _, course, _, version = boundary
    return dict(
        course_id=course.id,
        content_version_id=version.id,
        actor_user_id=admin.id,
        request_id=str(uuid4()),
    )


def test_review_cli_requires_exact_request_and_does_not_change_408_default():
    args = build_parser().parse_args(
        [
            "bind-current-review",
            "--course-id",
            "c",
            "--content-version-id",
            "v",
            "--actor-user-id",
            "u",
            "--request-id",
            "r",
        ]
    )
    assert args.request_id == "r"
    with pytest.raises(SystemExit):
        build_parser().parse_args(
            [
                "bind-current-review",
                "--course-id",
                "c",
                "--content-version-id",
                "v",
                "--actor-user-id",
                "u",
            ]
        )


def test_no_sqlite_fallback(database):
    with (
        database.session_factory() as session,
        pytest.raises(ContentDatabaseError, match="requires_postgresql"),
    ):
        bind_course_current_review(
            session, course_id="c", content_version_id="v", actor_user_id="u", request_id="r"
        )


def test_review_positive_and_replay_are_atomic_and_never_publish(boundary):
    session, connection, _, _, course, _, version = boundary
    args = args_for(boundary)
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    result = bind_course_current_teacher_review(session, **args)
    replay = bind_course_current_teacher_review(session, **args)
    assert result.binding_id == replay.binding_id
    assert result.status == "draft" and not result.replayed and replay.replayed
    connection.execute(text("RESET ROLE"))
    assert connection.scalar(text("SELECT count(*) FROM public.course_path_content_bindings")) == 1
    assert connection.scalar(text("SELECT count(*) FROM public.audit_events")) == 1
    session.refresh(version)
    session.refresh(course)
    assert version.status == "staging" and not version.teacher_approved
    assert course.current_content_version_id is None


@pytest.mark.parametrize(
    "change,code",
    [
        ("actor", "actor_denied"),
        ("disabled", "actor_denied"),
        ("wrong_scope", "actor_denied"),
        ("course", "course_unavailable"),
        ("approved", "version_not_ready"),
        ("published", "version_not_ready"),
        ("validation", "version_not_ready"),
        ("digest", "version_not_ready"),
        ("gate", "version_not_ready"),
        ("exam_408", "version_not_ready"),
        ("request", "invalid_request"),
    ],
)
def test_review_rejects_invalid_scope_lifecycle_and_metadata(boundary, change, code):
    session, connection, admin, other, course, _, version = boundary
    args = args_for(boundary)
    if change == "actor":
        args["actor_user_id"] = other.id
    elif change == "disabled":
        admin.status = "disabled"
    elif change == "wrong_scope":
        connection.execute(
            text("UPDATE public.user_roles SET scope_type='course',scope_id=:c"), {"c": course.id}
        )
    elif change == "course":
        course.status = "inactive"
    elif change == "approved":
        version.teacher_approved = True
    elif change == "published":
        published = ContentVersion(
            label="published-fixture",
            workbook_sha256="c" * 64,
            assets_sha256="d" * 64,
            source_workbook="fixture",
            source_assets="fixture",
            status="published",
            validation_status="ready",
            teacher_approved=True,
            validation_report=version.validation_report,
            materialization_sha256=version.materialization_sha256,
        )
        session.add(published)
        session.flush()
        args["content_version_id"] = published.id
    elif change == "validation":
        version.validation_status = "pending"
    elif change == "digest":
        version.materialization_sha256 = "broken"
    elif change == "gate":
        version.validation_report = {}
    elif change == "exam_408":
        version.validation_report = {
            **version.validation_report,
            "content_origin": {"course_path": "exam_408"},
        }
    elif change == "request":
        args["request_id"] = " "
    session.flush()
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    with pytest.raises(PreviewBindingBlocked) as error:
        bind_course_current_teacher_review(session, **args)
    assert error.value.blockers[0].code == "content_review_" + code
    connection.execute(text("RESET ROLE"))
    assert connection.scalar(text("SELECT count(*) FROM public.course_path_content_bindings")) == 0
    assert connection.scalar(text("SELECT count(*) FROM public.audit_events")) == 0


def test_draft_and_cross_course_conflicts_do_not_retire_or_replace(boundary):
    session, connection, _, _, _, course2, _ = boundary
    args = args_for(boundary)
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    result = bind_course_current_teacher_review(session, **args)
    for overrides, code in [
        ({"request_id": str(uuid4())}, "content_review_draft_conflict"),
        ({"course_id": course2.id, "request_id": str(uuid4())}, "content_review_cross_course"),
    ]:
        with pytest.raises(PreviewBindingBlocked) as error:
            bind_course_current_teacher_review(session, **{**args, **overrides})
        assert error.value.blockers[0].code == code
    connection.execute(text("RESET ROLE"))
    assert connection.execute(
        text("SELECT id,status FROM public.course_path_content_bindings")
    ).all() == [(result.binding_id, "draft")]


@pytest.mark.parametrize("change", ["retired", "hash"])
def test_old_request_cannot_resurrect_retired_or_changed_candidate(boundary, change):
    session, connection, _, _, _, _, version = boundary
    args = args_for(boundary)
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    bind_course_current_teacher_review(session, **args)
    connection.execute(text("RESET ROLE"))
    if change == "retired":
        connection.execute(text("UPDATE public.course_path_content_bindings SET status='retired'"))
    else:
        version.assets_sha256 = "c" * 64
        session.flush()
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    with pytest.raises(PreviewBindingBlocked) as error:
        bind_course_current_teacher_review(session, **args)
    assert error.value.blockers[0].code == "content_review_stale_request"


def test_cli_service_recomputes_rows_and_rolls_back_failed_binding(boundary):
    session, connection, _, _, _, _, version = boundary
    # A valid-looking but incorrect digest must not survive the service read-back.
    version.materialization_sha256 = "d" * 64
    session.flush()
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    with pytest.raises(PreviewBindingBlocked) as error:
        bind_course_current_teacher_review(session, **args_for(boundary))
    assert error.value.blockers[0].code == "content_materialization_mismatch"
    connection.execute(text("RESET ROLE"))
    assert connection.scalar(text("SELECT count(*) FROM public.course_path_content_bindings")) == 0
    assert connection.scalar(text("SELECT count(*) FROM public.audit_events")) == 0


def test_review_role_has_only_narrow_function_and_no_lifecycle_dml(boundary):
    _, connection, *_ = boundary
    definition = connection.execute(
        text(
            "SELECT p.prosecdef,p.proconfig,r.rolname FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_roles r ON r.oid=p.proowner "
            "WHERE n.nspname='content_api' AND p.proname='bind_course_current_review'"
        )
    ).one()
    assert tuple(definition) == (True, ["search_path=pg_catalog"], "os_agent_content_review_owner")
    assert (
        connection.scalar(
            text("SELECT rolcanlogin FROM pg_roles WHERE rolname='os_agent_content_review_owner'")
        )
        is False
    )
    assert (
        connection.scalar(
            text(
                "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace, "
                "LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
                "WHERE n.nspname='content_api' AND a.grantee=0 AND a.privilege_type='EXECUTE'"
            )
        )
        == 0
    )
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    for statement in [
        "UPDATE public.content_versions SET teacher_approved=true WHERE false",
        "UPDATE public.content_versions SET status='published' WHERE false",
        "UPDATE public.courses SET current_content_version_id=NULL WHERE false",
        "UPDATE public.course_path_content_bindings SET status='active' WHERE false",
        "INSERT INTO public.course_path_content_bindings(id) VALUES ('bad')",
        "INSERT INTO public.audit_events(id) VALUES ('bad')",
        "SELECT password_hash FROM public.users LIMIT 1",
    ]:
        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.execute(text(statement))
        assert denied.value.orig.sqlstate == "42501"


def test_full_original_candidate_keeps_beginner_review_and_quarantines_final(boundary, tmp_path):
    session, connection, admin, ordinary, course, _, _ = boundary
    receipt_path = (
        SQL.parents[2] / "outputs/20260831-beginner-full-path-original/build-receipt.json"
    )
    receipt = json.loads(receipt_path.read_text())
    staged = stage_content_package(
        session,
        Path(receipt["candidate_workbook"]),
        Path(receipt["candidate_assets"]),
        "task4a-original-candidate-fixture",
    )
    # A teacher identity is a fixture, not a real teacher's approval of the course.
    teacher = User(external_subject="fixture-teacher")
    teacher_role = Role(code="teacher", name="Teacher fixture")
    session.add_all([teacher, teacher_role])
    session.flush()
    session.add(
        UserRole(
            user_id=teacher.id,
            role_id=teacher_role.id,
            scope_type="content_version",
            scope_id=staged.content_version_id,
        )
    )
    session.flush()
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    result = bind_course_current_teacher_review(
        session,
        course_id=course.id,
        content_version_id=staged.content_version_id,
        actor_user_id=admin.id,
        request_id=str(uuid4()),
    )
    connection.execute(text("RESET ROLE"))
    assert school_final_pool_quarantined(session, staged.content_version_id)
    for path in ("beginner", "final_review"):
        authority = resolve_course_current_authority(
            session,
            user_id=teacher.id,
            course_id=course.id,
            path_type=path,
        )
        if path == "final_review":
            # Teacher review does not bypass the independently imposed source quarantine.
            assert authority is None
        else:
            assert authority is not None
            assert authority.binding_id == result.binding_id
            assert authority.content_version_id == staged.content_version_id
            assert authority.access_mode == "teacher_review_online" and not authority.writable
        assert (
            resolve_course_current_authority(
                session,
                user_id=ordinary.id,
                course_id=course.id,
                path_type=path,
            )
            is None
        )
    for table, count in [
        ("learning_stages", 21),
        ("teaching_content_blocks", 698),
    ]:
        assert (
            connection.scalar(
                text(f"SELECT count(*) FROM public.{table} WHERE content_version_id=:id"),
                {"id": staged.content_version_id},
            )
            == count
        )
    # Retired compatibility nodes still exist; only the 64 stage-mapped lessons
    # belong to the new teaching route.
    assert (
        connection.scalar(
            text(
                "SELECT count(DISTINCT knowledge_point_id) "
                "FROM public.learning_stage_knowledge_points "
                "WHERE content_version_id=:id"
            ),
            {"id": staged.content_version_id},
        )
        == 64
    )
    excluded_before = connection.scalar(
        text(
            "SELECT count(*) FROM public.remediation_routes "
            "WHERE content_version_id=:id AND rule_status='excluded'"
        ),
        {"id": staged.content_version_id},
    )
    connection.execute(text("SET LOCAL ROLE os_agent_content"))
    for mutation in [
        "UPDATE public.teaching_content_blocks SET title='changed' WHERE content_version_id=:id",
        "DELETE FROM public.content_assets WHERE content_version_id=:id",
        "UPDATE public.question_knowledge_points SET weight=0.5 WHERE question_id IN "
        "(SELECT id FROM public.questions WHERE content_version_id=:id)",
    ]:
        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.execute(text(mutation), {"id": staged.content_version_id})
        assert denied.value.orig.sqlstate == "42501"
        assert "immutable to author" in denied.value.orig.diag.message_primary
    connection.execute(text("RESET ROLE"))
    session.add(
        UserRole(
            user_id=teacher.id, role_id=teacher_role.id, scope_type="course", scope_id=course.id
        )
    )
    session.flush()
    version = session.get(ContentVersion, staged.content_version_id)
    assert version is not None
    path = _approval_file(tmp_path, version, course.id, teacher.id)
    connection.execute(text("SET LOCAL ROLE os_agent_content_approval"))
    for _ in range(2):
        approved = apply_teacher_approval(
            session, path, teacher_user_id=teacher.id, request_id="full-approval"
        )
        assert approved.status == "approved" and approved.teacher_approved
    connection.execute(text("RESET ROLE"))
    assert (
        connection.scalar(
            text(
                "SELECT count(*) FROM public.remediation_routes "
                "WHERE content_version_id=:id AND rule_status='excluded'"
            ),
            {"id": version.id},
        )
        == excluded_before
    )
    assert version.materialization_sha256 == content_materialization_sha256(session, version.id)
    assert (
        connection.scalar(
            text("SELECT count(*) FROM public.audit_events WHERE action='content.teacher_approved'")
        )
        == 1
    )
    session.refresh(course)
    assert course.current_content_version_id is None
    # Approval is not publication: the teacher can still inspect the draft
    # until a separately authorized course-current transition activates it.
    for learning_path in ("beginner", "final_review"):
        authority = resolve_course_current_authority(
            session,
            user_id=teacher.id,
            course_id=course.id,
            path_type=learning_path,
        )
        if learning_path == "final_review":
            assert authority is None
        else:
            assert authority is not None and not authority.writable
            assert authority.access_mode == "teacher_review_online"


@pytest.mark.parametrize(
    "caller,function",
    [
        ("os_agent_content_review", "approve"),
        ("os_agent_content", "approve"),
        ("os_agent_content_approval", "bind"),
        ("os_agent_content", "bind"),
        ("os_agent_runtime", "approve"),
        ("os_agent_runtime", "bind"),
    ],
)
def test_content_function_callers_are_isolated(boundary, caller, function):
    _, connection, *_ = boundary
    connection.exec_driver_sql(f"SET LOCAL ROLE {caller}")
    call = (
        "SELECT * FROM content_api.approve_content_version('v','u','a','b','c','d','r')"
        if function == "approve"
        else "SELECT * FROM content_api.bind_course_current_review('c','v','u','r')"
    )
    with pytest.raises(DBAPIError) as denied, connection.begin_nested():
        connection.execute(text(call))
    assert denied.value.orig.sqlstate == "42501"


@pytest.mark.parametrize(
    "corruption",
    [
        None,
        "superuser",
        "member",
        "cross_execute",
        "public_execute",
        "disabled_trigger",
        "definer_trigger",
        "partial_trigger",
    ],
)
def test_authoritative_privilege_audit_covers_content_boundary(boundary, corruption):
    _, connection, *_ = boundary
    audit = SQL.with_name("privilege-audit.sql").read_text().replace("\\set ON_ERROR_STOP on", "")
    with connection.connection.driver_connection.cursor() as cursor:
        cursor.execute(audit)
    changes = {
        "superuser": "ALTER ROLE os_agent_content_approval SUPERUSER",
        "member": "GRANT os_agent_content_review_owner TO os_agent_content_review",
        "cross_execute": "GRANT EXECUTE ON FUNCTION "
        "content_api.approve_content_version(text,text,text,text,text,text,text) "
        "TO os_agent_content_review",
        "public_execute": "GRANT EXECUTE ON FUNCTION "
        "content_api.bind_course_current_review(text,text,text,text) TO PUBLIC",
        "disabled_trigger": "ALTER TABLE public.questions "
        "DISABLE TRIGGER os_agent_content_review_freeze",
        "definer_trigger": "ALTER FUNCTION content_api.guard_content_authoring() SECURITY DEFINER",
        "partial_trigger": "CREATE OR REPLACE TRIGGER os_agent_content_review_freeze "
        "BEFORE INSERT ON public.questions FOR EACH ROW "
        "EXECUTE FUNCTION content_api.guard_content_authoring()",
    }
    if corruption:
        connection.exec_driver_sql(changes[corruption])
        with (
            pytest.raises(PsycopgError),
            connection.begin_nested(),
            connection.connection.driver_connection.cursor() as cursor,
        ):
            cursor.execute(audit)


def test_approval_request_cannot_be_reused_for_another_version(approval_boundary, tmp_path):
    session, connection, teacher, course, _, _first, path = approval_boundary
    connection.execute(text("SET LOCAL ROLE os_agent_content_approval"))
    apply_teacher_approval(
        session, path, teacher_user_id=teacher.id, request_id="fixed-approval-id"
    )
    connection.execute(text("RESET ROLE"))
    connection.execute(text("UPDATE public.course_path_content_bindings SET status='retired'"))
    second = ContentVersion(
        label="second",
        workbook_sha256="c" * 64,
        assets_sha256="d" * 64,
        source_workbook="fixture",
        source_assets="fixture",
        status="staging",
        validation_status="ready",
        teacher_approved=False,
        validation_report={"gates": {"source_integrity": "passed", "teacher_parameters": "passed"}},
    )
    session.add(second)
    session.flush()
    second.materialization_sha256 = content_materialization_sha256(session, second.id)
    session.flush()
    admin_id = connection.scalar(
        text("SELECT user_id FROM public.user_roles WHERE scope_type='system'")
    )
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    bind_course_current_teacher_review(
        session,
        course_id=course.id,
        content_version_id=second.id,
        actor_user_id=admin_id,
        request_id="second-binding",
    )
    connection.execute(text("RESET ROLE"))
    second_path = _approval_file(tmp_path, second, course.id, teacher.id)
    connection.execute(text("SET LOCAL ROLE os_agent_content_approval"))
    with pytest.raises(ContentApprovalBlocked) as error:
        apply_teacher_approval(
            session, second_path, teacher_user_id=teacher.id, request_id="fixed-approval-id"
        )
    assert error.value.blockers[0].code == "content_approval_request_conflict"
    session.refresh(second)
    assert second.status == "staging" and not second.teacher_approved


def test_review_request_cannot_cross_paths_and_408_draft_replacement_still_works(boundary):
    session, connection, admin, _, _, course2, _ = boundary
    first_args = args_for(boundary)
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    bind_course_current_teacher_review(session, **first_args)
    connection.execute(text("RESET ROLE"))
    drafts = []
    for suffix in ("c", "d"):
        v = ContentVersion(
            label="exam-" + suffix,
            workbook_sha256=suffix * 64,
            assets_sha256=suffix * 64,
            source_workbook="fixture",
            source_assets="fixture",
            status="staging",
            validation_status="ready",
            teacher_approved=False,
            validation_report={
                "gates": {"source_integrity": "passed", "teacher_parameters": "passed"},
                "content_origin": {
                    "kind": "original",
                    "course_path": "exam_408",
                    "rights_status": "owned",
                },
            },
        )
        session.add(v)
        session.flush()
        v.materialization_sha256 = content_materialization_sha256(session, v.id)
        session.flush()
        drafts.append(v)
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    with pytest.raises(PreviewBindingBlocked) as error:
        bind_course_path_teacher_review(
            session,
            course_id=course2.id,
            content_version_id=drafts[0].id,
            actor_user_id=admin.id,
            request_id=first_args["request_id"],
        )
    assert error.value.blockers[0].code == "content_review_request_conflict"
    old = bind_course_path_teacher_review(
        session,
        course_id=course2.id,
        content_version_id=drafts[0].id,
        actor_user_id=admin.id,
        request_id="first-408-draft",
    )
    new = bind_course_path_teacher_review(
        session,
        course_id=course2.id,
        content_version_id=drafts[1].id,
        actor_user_id=admin.id,
        request_id="second-408-draft",
    )
    session.refresh(old)
    assert old.status == "retired" and new.status == "draft"


def _approval_file(tmp_path, version, course_id, teacher_id, *, change=None):
    from test_content_approval import approval_payload

    payload = approval_payload(version.workbook_sha256)
    payload.update(
        content_version=version.label,
        assets_sha256=version.assets_sha256,
        materialization_sha256=version.materialization_sha256,
        course_id=course_id,
    )
    payload["approved_by"]["user_id"] = teacher_id
    if change:
        change(payload)
    path = tmp_path / "approval-fixture.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def approval_boundary(boundary, tmp_path):
    session, connection, _admin, teacher, course, other_course, version = boundary
    role = Role(code="teacher", name="Fixture Teacher")
    session.add(role)
    session.flush()
    session.add(
        UserRole(user_id=teacher.id, role_id=role.id, scope_type="course", scope_id=course.id)
    )
    session.flush()
    connection.execute(text("SET LOCAL ROLE os_agent_content_review"))
    bind_course_current_teacher_review(session, **args_for(boundary))
    connection.execute(text("RESET ROLE"))
    path = _approval_file(tmp_path, version, course.id, teacher.id)
    return session, connection, teacher, course, other_course, version, path


@pytest.mark.parametrize("path_type", ["course_current", "exam_408"])
@pytest.mark.parametrize("change", [None, "pointer", "retired", "parameters", "teacher_scope"])
def test_late_teacher_approval_preserves_publication_and_exact_content(
    approval_boundary, tmp_path, path_type, change,
):
    session, connection, teacher, course, other_course, draft, _ = approval_boundary
    # Seed an already-published snapshot as fixture owner. The production release
    # role remains read-only until the separate prepared-transition implementation.
    version = ContentVersion(
        label=draft.label, workbook_sha256="e" * 64, assets_sha256="f" * 64,
        source_workbook="fixture", source_assets="fixture", status="published",
        validation_status="ready", validation_report=draft.validation_report,
        teacher_approved=False,
    )
    session.add(version)
    session.flush()
    stage = LearningStage(
        content_version_id=version.id, source_id="late-stage", stage_order=1,
        chapter="Fixture", difficulty_level="beginner", objective="Fixture objective",
        pass_condition="fixture pass", failure_action="fixture remedy",
        parameter_status="pending" if change == "parameters" else "excluded",
    )
    session.add(stage)
    session.flush()
    connection.execute(text("UPDATE public.courses SET current_content_version_id=:v WHERE id=:c"),
                       {"v": version.id if change != "pointer" else None, "c": course.id})
    connection.execute(text(
        "UPDATE public.course_path_content_bindings "
        "SET status=:status,path_type=:path,content_version_id=:v"
    ), {"status": "retired" if change == "retired" else "active", "path": path_type,
        "v": version.id})
    if change == "teacher_scope":
        connection.execute(text("UPDATE public.user_roles SET scope_id=:c WHERE user_id=:u"),
                           {"c": other_course.id, "u": teacher.id})
    version.materialization_sha256 = content_materialization_sha256(session, version.id)
    session.flush()
    digest = version.materialization_sha256
    path = _approval_file(tmp_path, version, course.id, teacher.id)
    connection.execute(text("SET LOCAL ROLE os_agent_content_approval"))
    expected = {
        "retired": "binding_missing", "parameters": "runtime_parameters_not_canonical",
        "teacher_scope": "teacher_denied",
    }.get(change)
    if change == "pointer" and path_type == "course_current":
        expected = "binding_missing"
    if expected:
        with pytest.raises(ContentApprovalBlocked) as error:
            apply_teacher_approval(session, path, teacher_user_id=teacher.id, request_id="late")
        assert error.value.blockers[0].code == "content_approval_" + expected
    else:
        result = apply_teacher_approval(
            session, path, teacher_user_id=teacher.id, request_id="late"
        )
        replay = apply_teacher_approval(
            session, path, teacher_user_id=teacher.id, request_id="late"
        )
        assert result == replay
        assert result.status == "published" and result.teacher_approved
    connection.execute(text("RESET ROLE"))
    session.refresh(version)
    session.refresh(course)
    session.refresh(stage)
    assert version.status == "published"
    assert version.teacher_approved is (expected is None)
    assert version.materialization_sha256 == digest
    assert digest == content_materialization_sha256(session, version.id)
    assert stage.parameter_status == ("pending" if change == "parameters" else "excluded")
    assert course.current_content_version_id == (None if change == "pointer" else version.id)


@pytest.mark.parametrize(
    "change,code",
    [
        ("teacher", "teacher_denied"),
        ("scope", "teacher_denied"),
        ("digest", "hash_mismatch"),
        ("label", "version_not_ready"),
        ("identity", "invalid_record"),
        ("retired", "binding_missing"),
        ("decision", "decisions_incomplete"),
    ],
)
def test_approval_rejects_bad_teacher_or_stale_exact_evidence(approval_boundary, change, code):
    session, connection, teacher, _course, other_course, version, path = approval_boundary
    payload = json.loads(path.read_text())
    if change == "teacher":
        teacher.status = "disabled"
    elif change == "scope":
        connection.execute(
            text("UPDATE public.user_roles SET scope_id=:other WHERE user_id=:id"),
            {"other": other_course.id, "id": teacher.id},
        )
    elif change == "digest":
        payload["materialization_sha256"] = "f" * 64
    elif change == "label":
        payload["content_version"] = "wrong"
    elif change == "identity":
        payload["approved_by"]["user_id"] = "other"
    elif change == "retired":
        connection.execute(text("UPDATE public.course_path_content_bindings SET status='retired'"))
    elif change == "decision":
        payload["decisions"]["mastery_rules"].pop("MR-10")
    path.write_text(json.dumps(payload), encoding="utf-8")
    session.flush()
    connection.execute(text("SET LOCAL ROLE os_agent_content_approval"))
    with pytest.raises(ContentApprovalBlocked) as error:
        apply_teacher_approval(
            session, path, teacher_user_id=teacher.id, request_id="approval-test"
        )
    # Incomplete decisions can be rejected earlier by the existing JSON validator.
    expected = (
        "mastery_rule_decision_incomplete" if change == "decision" else "content_approval_" + code
    )
    assert error.value.blockers[0].code == expected
    session.refresh(version)
    assert version.status == "staging" and not version.teacher_approved


def test_content_author_cannot_approve_or_edit_reviewed_rows(approval_boundary):
    _, connection, _, _, _, version, _ = approval_boundary
    connection.execute(text("SET LOCAL ROLE os_agent_content"))
    for statement in [
        "UPDATE public.content_versions SET teacher_approved=true WHERE id=:id",
        "UPDATE public.content_versions SET status='approved' WHERE id=:id",
        "UPDATE public.content_versions SET label='changed' WHERE id=:id",
        "UPDATE public.course_path_content_bindings SET status='active' "
        "WHERE content_version_id=:id",
        "INSERT INTO public.content_versions(id,label,workbook_sha256,assets_sha256,"
        "source_workbook,source_assets,"
        "status,validation_status,validation_report,teacher_approved,created_at) "
        "VALUES('forged','forged','c','d','x','y','staging','ready','{}',true,now())",
    ]:
        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.execute(text(statement), {"id": version.id})
        assert denied.value.orig.sqlstate == "42501"


@pytest.mark.parametrize(
    "corruption,expected",
    [
        ("bytes", "invalid_record"),
        ("json", "invalid_record"),
        ("identity", "invalid_record"),
        ("decision", "decisions_incomplete"),
        ("blueprint", "decisions_incomplete"),
        ("remediation", "decisions_incomplete"),
    ],
)
def test_direct_sql_cannot_skip_json_or_file_checks(approval_boundary, corruption, expected):
    session, connection, teacher, _, _, version, path = approval_boundary
    payload = json.loads(path.read_text())
    if corruption == "identity":
        payload["approved_by"]["user_id"] = "other"
    elif corruption == "decision":
        payload["decisions"]["mastery_rules"].pop("MR-10")
    elif corruption == "blueprint":
        payload["decisions"].pop("stage_blueprints")
    elif corruption == "remediation":
        payload["decisions"]["remediation_routes"]["decision"] = "pending"
    raw = json.dumps(payload, ensure_ascii=False) if corruption != "json" else "not-json"
    digest = hashlib.sha256(raw.encode()).hexdigest() if corruption != "bytes" else "0" * 64
    connection.execute(text("SET LOCAL ROLE os_agent_content_approval"))
    with pytest.raises(ContentDatabaseError) as error, session.begin_nested():
        approve_content_version(
            session,
            content_version_id=version.id,
            teacher_user_id=teacher.id,
            workbook_sha256=version.workbook_sha256,
            assets_sha256=version.assets_sha256,
            materialization_sha256=version.materialization_sha256,
            approval_file_sha256=digest,
            request_id="direct-sql-approval",
            raw_approval=raw,
        )
    assert error.value.code == "content_approval_" + expected
    session.refresh(version)
    assert version.status == "staging" and not version.teacher_approved


@pytest.mark.parametrize("owner", ["os_agent_content_review", "os_agent_content_review_owner"])
def test_reinstall_refuses_implicit_extra_function_ownership(boundary, owner):
    _, connection, *_ = boundary
    connection.exec_driver_sql(
        "CREATE FUNCTION content_api.test_owned_extra() RETURNS int LANGUAGE sql AS 'SELECT 1'"
    )
    # `owner` is an internal fixed parameter list, not CLI/user SQL input.
    connection.exec_driver_sql(f"ALTER FUNCTION content_api.test_owned_extra() OWNER TO {owner}")
    with (
        pytest.raises(PsycopgError, match="operator repair required"),
        connection.begin_nested(),
        connection.connection.driver_connection.cursor() as cursor,
    ):
        cursor.execute(SQL.read_text())
    assert (
        connection.scalar(
            text(
                "SELECT r.rolname FROM pg_proc p JOIN pg_roles r ON r.oid=p.proowner "
                "WHERE p.oid='content_api.test_owned_extra()'::regprocedure"
            )
        )
        == owner
    )


def test_reinstall_removes_prior_role_and_column_privilege_drift(boundary):
    _, connection, *_ = boundary
    connection.exec_driver_sql("ALTER ROLE os_agent_content_review SUPERUSER INHERIT BYPASSRLS")
    connection.exec_driver_sql("ALTER ROLE os_agent_content_review_owner LOGIN")
    connection.exec_driver_sql("GRANT os_agent_content_review_owner TO os_agent_content_review")
    connection.exec_driver_sql("ALTER SCHEMA content_api OWNER TO CURRENT_USER")
    connection.exec_driver_sql(
        "GRANT CREATE ON SCHEMA content_api,public TO os_agent_content_review"
    )
    connection.exec_driver_sql(
        "GRANT UPDATE (teacher_approved) ON public.content_versions TO os_agent_content_review"
    )
    connection.exec_driver_sql("GRANT UPDATE ON public.courses TO os_agent_content_review")
    connection.exec_driver_sql(
        "CREATE FUNCTION content_api.test_extra() RETURNS int LANGUAGE sql AS 'SELECT 1'"
    )
    connection.exec_driver_sql(
        "GRANT EXECUTE ON FUNCTION content_api.test_extra() TO os_agent_content_review"
    )
    with connection.connection.driver_connection.cursor() as cursor:
        cursor.execute(SQL.read_text())
    assert connection.execute(
        text(
            "SELECT rolname,rolcanlogin,rolsuper,rolinherit,rolbypassrls FROM pg_roles "
            "WHERE rolname IN ('os_agent_content_review','os_agent_content_review_owner') "
            "ORDER BY rolname"
        )
    ).all() == [
        ("os_agent_content_review", True, False, False, False),
        ("os_agent_content_review_owner", False, False, False, False),
    ]
    assert (
        connection.scalar(
            text(
                "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r "
                "ON r.oid=m.roleid OR r.oid=m.member "
                "WHERE r.rolname IN ('os_agent_content_review','os_agent_content_review_owner')"
            )
        )
        == 0
    )
    assert (
        connection.scalar(
            text(
                "SELECT r.rolname FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner "
                "WHERE n.nspname='content_api'"
            )
        )
        == "os_agent_content_review_owner"
    )
    assert (
        connection.scalar(
            text(
                "SELECT has_schema_privilege('os_agent_content_review','public','CREATE') OR "
                "has_schema_privilege('os_agent_content_review','content_api','CREATE')"
            )
        )
        is False
    )
    assert connection.execute(
        text(
            "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
            "WHERE n.nspname='content_api' "
            "AND has_function_privilege('os_agent_content_review',p.oid,'EXECUTE') "
            "ORDER BY p.proname"
        )
    ).scalars().all() == ["bind_course_current_review", "bind_exam_408_review"]
    test_review_role_has_only_narrow_function_and_no_lifecycle_dml(boundary)


@pytest.mark.parametrize(
    "statement",
    [
        "REVOKE SELECT ON public.questions FROM os_agent_content_review",
        "REVOKE EXECUTE ON FUNCTION content_api.bind_course_current_review(text,text,text,text) "
        "FROM os_agent_content_review",
    ],
)
def test_missing_function_or_readback_permission_never_falls_back_or_retains_rows(
    boundary, statement
):
    session, connection, *_ = boundary
    args = args_for(boundary)
    connection.exec_driver_sql(statement)
    connection.exec_driver_sql("SET LOCAL ROLE os_agent_content_review")
    with pytest.raises(PreviewBindingBlocked) as error:
        bind_course_current_teacher_review(session, **args)
    assert error.value.blockers[0].code == "content_review_database_unavailable"
    connection.exec_driver_sql("RESET ROLE")
    assert connection.scalar(text("SELECT count(*) FROM public.course_path_content_bindings")) == 0
    assert connection.scalar(text("SELECT count(*) FROM public.audit_events")) == 0
