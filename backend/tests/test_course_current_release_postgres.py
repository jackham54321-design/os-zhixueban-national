from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from os_agent_system.core.database import Base
from os_agent_system.modules import models as _models  # noqa: F401

URL = os.environ.get("OS_AGENT_COURSE_CURRENT_RELEASE_TEST_URL")
BOUNDARY = os.path.join(
    os.path.dirname(__file__), "../../infra/postgres/course-current-release-boundary.sql"
)
LEAST_PRIVILEGE = os.path.join(
    os.path.dirname(__file__), "../../infra/postgres/least-privilege.sql"
)
APPROVAL = os.path.join(
    os.path.dirname(__file__), "../../infra/postgres/content-approval-boundary.sql"
)
IDENTITY = os.path.join(os.path.dirname(__file__), "../../infra/postgres/identity-boundary.sql")
MATERIALIZATION = os.path.join(
    os.path.dirname(__file__), "../../infra/postgres/content-materialization.sql"
)


def _sql(path: str) -> str:
    return Path(path).read_text(encoding="utf-8").replace("\\set ON_ERROR_STOP on", "")


def _execute(connection, statement: str, parameters: dict | None = None):
    return connection.execute(text(statement), parameters or {})


@pytest.fixture(scope="module")
def release_db():
    if not URL:
        pytest.skip("OS_AGENT_COURSE_CURRENT_RELEASE_TEST_URL is not configured")
    engine = create_engine(URL)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            assert (
                connection.scalar(
                    __import__("sqlalchemy").text(
                        "SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname='public'"
                    )
                )
                == 0
            )
            Base.metadata.create_all(connection)
            connection.exec_driver_sql(
                "CREATE TABLE public.alembic_version (version_num varchar(32) PRIMARY KEY)"
            )
            connection.exec_driver_sql(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles "
                "WHERE rolname='os_agent_release') "
                "THEN CREATE ROLE os_agent_release LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                "NOINHERIT NOREPLICATION NOBYPASSRLS; END IF; END $$"
            )
            with connection.connection.driver_connection.cursor() as cursor:
                privilege = Path(LEAST_PRIVILEGE).read_text(encoding="utf-8")
                prefix, remainder = privilege.split("SELECT format(", 1)
                connect_query, remainder = remainder.split("\\gexec", 1)
                cursor.execute(prefix.replace("\\set ON_ERROR_STOP on", ""))
                cursor.execute("SELECT format(" + connect_query)
                cursor.execute(cursor.fetchone()[0])
                cursor.execute(remainder.split("\\ir ", 1)[0])
                cursor.execute(_sql(APPROVAL))
                cursor.execute(_sql(MATERIALIZATION))
                cursor.execute(_sql(BOUNDARY))
                cursor.execute(_sql(IDENTITY))
            yield connection
        finally:
            transaction.rollback()
    engine.dispose()


def test_prepare_publish_then_armed_disable_is_atomic_and_replayable(release_db) -> None:
    ids = {
        name: str(uuid4()) for name in ("admin", "role", "course", "old", "new", "active", "draft")
    }
    auth_disable, auth_publish = "a" * 64, "b" * 64
    with release_db.begin_nested():
        _execute(
            release_db,
            "INSERT INTO users(id,external_subject,status,created_at) VALUES "
            "(:id,'admin','active',CURRENT_TIMESTAMP)",
            {"id": ids["admin"]},
        )
        role_id = release_db.scalar(text("SELECT id FROM roles WHERE code='admin'"))
        if role_id is None:
            _execute(
                release_db,
                "INSERT INTO roles(id,code,name) VALUES (:id,'admin','admin')",
                {"id": ids["role"]},
            )
            role_id = ids["role"]
        _execute(
            release_db,
            "INSERT INTO user_roles(id,user_id,role_id,scope_type) VALUES "
            "(:id,:user,:role,'system')",
            {"id": str(uuid4()), "user": ids["admin"], "role": role_id},
        )
        _execute(
            release_db,
            "INSERT INTO courses(id,code,title,status,created_at) VALUES "
            "(:id,'TEST','Test','active',CURRENT_TIMESTAMP)",
            {"id": ids["course"]},
        )
        report = json.dumps(
            {
                "gates": {"source_integrity": "passed", "teacher_parameters": "passed"},
                "content_origin": {"course_path": "course_current"},
            }
        )
        for version, label, status, workbook, assets in (
            (ids["old"], "old", "published", "c" * 64, "d" * 64),
            (ids["new"], "new", "staging", "e" * 64, "f" * 64),
        ):
            _execute(
                release_db,
                "INSERT INTO content_versions(id,label,workbook_sha256,assets_sha256,"
                "source_workbook,source_assets,status,validation_status,validation_report,"
                "teacher_approved,created_at) VALUES (:id,:label,:workbook,:assets,'w','a',"
                ":status,'ready',:report,false,CURRENT_TIMESTAMP)",
                {
                    "id": version,
                    "label": label,
                    "workbook": workbook,
                    "assets": assets,
                    "status": status,
                    "report": report,
                },
            )
        _execute(
            release_db,
            "UPDATE content_versions SET materialization_sha256="
            "content_api.materialization_sha256(id)",
        )
        _execute(
            release_db,
            "UPDATE courses SET current_content_version_id=:version WHERE id=:course",
            {"version": ids["old"], "course": ids["course"]},
        )
        _execute(
            release_db,
            "INSERT INTO course_path_content_bindings(id,course_id,path_type,content_version_id,"
            "status,bound_at) VALUES (:id,:course,'course_current',:version,'active',"
            "CURRENT_TIMESTAMP),"
            "(:draft,:course,'course_current',:new,'draft',CURRENT_TIMESTAMP)",
            {
                "id": ids["active"],
                "draft": ids["draft"],
                "course": ids["course"],
                "version": ids["old"],
                "new": ids["new"],
            },
        )
        new_hash = release_db.scalar(
            __import__("sqlalchemy").text(
                "SELECT materialization_sha256 FROM content_versions WHERE id=:id"
            ),
            {"id": ids["new"]},
        )

        def prepare(operation: str, release: str, auth: str, request: str, pair: str | None):
            args = {
                "op": operation,
                "release": release,
                "course": ids["course"],
                "pointer": ids["old"],
                "active": ids["active"],
                "draft": ids["draft"],
                "source": ids["old"],
                "target": ids["new"],
                "workbook": "e" * 64,
                "assets": "f" * 64,
                "materialization": new_hash,
                "auth": auth,
                "pair": pair,
                "request": request,
                "user": ids["admin"],
            }
            _execute(release_db, "SET LOCAL ROLE os_agent_release_prepare")
            _execute(
                release_db,
                "SELECT set_config('release_api.prepare_context', :context, true)",
                {
                    "context": json.dumps(
                        {
                            "publisher_user_id": ids["admin"],
                            "approved_by": "admin",
                            "authorization_sha256": auth,
                        }
                    )
                },
            )
            result = _execute(
                release_db,
                "SELECT * FROM release_api.prepare_course_current_transition(:op,:release,:course,"
                ":pointer,:active,:draft,:source,:target,:workbook,:assets,:materialization,NULL,"
                ":auth,NULL,CURRENT_TIMESTAMP + INTERVAL '1 hour',:pair,:request)",
                args,
            ).first()
            _execute(release_db, "RESET ROLE")
            return result

        disable = prepare(
            "disable_course_current", "disable", auth_disable, "disable-request", None
        )
        publish = prepare(
            "publish_course_current", "publish", auth_publish, "publish-request", disable[0]
        )
        receipt = release_db.scalar(
            __import__("sqlalchemy").text(
                "SELECT receipt_sha256 FROM release_prepared_authorizations WHERE id=:id"
            ),
            {"id": publish[0]},
        )
        _execute(release_db, "SET LOCAL ROLE os_agent_release")
        executed = _execute(
            release_db,
            "SELECT * FROM release_api.execute_course_current_transition(:id,:receipt,:request)",
            {"id": publish[0], "receipt": receipt, "request": "publish-execute"},
        ).first()
        replay = _execute(
            release_db,
            "SELECT * FROM release_api.execute_course_current_transition(:id,:receipt,:request)",
            {"id": publish[0], "receipt": receipt, "request": "publish-execute"},
        ).first()
        assert executed[0] == "publish_course_current" and executed[4] == "consumed"
        assert replay[-1] is True
        armed = release_db.scalar(
            __import__("sqlalchemy").text(
                "SELECT state FROM release_prepared_authorizations WHERE id=:id"
            ),
            {"id": disable[0]},
        )
        assert armed == "armed"
        _execute(release_db, "RESET ROLE")
        _execute(
            release_db, "UPDATE courses SET status='inactive' WHERE id=:id", {"id": ids["course"]}
        )
        _execute(
            release_db,
            "UPDATE content_versions SET validation_status='pending' WHERE id=:id",
            {"id": ids["new"]},
        )
        armed_receipt = release_db.scalar(
            __import__("sqlalchemy").text(
                "SELECT receipt_sha256 FROM release_prepared_authorizations WHERE id=:id"
            ),
            {"id": disable[0]},
        )
        _execute(release_db, "SET LOCAL ROLE os_agent_release")
        disabled = _execute(
            release_db,
            "SELECT * FROM release_api.execute_course_current_transition(:id,:receipt,:request)",
            {"id": disable[0], "receipt": armed_receipt, "request": "disable-execute"},
        ).first()
        _execute(release_db, "RESET ROLE")
        assert disabled[0] == "disable_course_current" and disabled[4] == "consumed"
        assert release_db.scalar(
            __import__("sqlalchemy").text(
                "SELECT current_content_version_id IS NULL FROM courses WHERE id=:id"
            ),
            {"id": ids["course"]},
        )


def test_prepared_roles_expose_only_their_narrow_api(release_db) -> None:
    assert not release_db.scalar(
        text(
            "SELECT has_table_privilege('os_agent_release_prepare', "
            "'release_prepared_authorizations', 'INSERT')"
        )
    )
    assert not release_db.scalar(
        text("SELECT has_table_privilege('os_agent_release', 'release_consumptions', 'INSERT')")
    )
    assert release_db.scalar(
        text(
            "SELECT has_function_privilege('os_agent_release_prepare', "
            "'release_api.prepare_course_current_transition(text,text,text,text,"
            "text,text,text,text,text,text,text,text,text,text,timestamptz,text,text)', "
            "'EXECUTE')"
        )
    )


def test_exam_408_prepared_publish_and_armed_disable_leave_course_current_untouched(
    release_db,
) -> None:
    ids = {
        name: str(uuid4())
        for name in (
            "admin", "role", "course", "current", "exam_old", "exam_new",
            "current_binding", "exam_active", "exam_draft",
        )
    }
    report = json.dumps(
        {
            "gates": {"source_integrity": "passed", "teacher_parameters": "passed"},
            "content_origin": {
                "kind": "original",
                "course_path": "exam_408",
                "scope": "full_operating_system_course",
                "rights_status": "owned",
            },
        }
    )
    with release_db.begin_nested():
        _execute(
            release_db,
            "INSERT INTO users(id,external_subject,status,created_at) VALUES "
            "(:id,'exam-admin','active',CURRENT_TIMESTAMP)",
            {"id": ids["admin"]},
        )
        role_id = release_db.scalar(text("SELECT id FROM roles WHERE code='admin'"))
        if role_id is None:
            _execute(
                release_db,
                "INSERT INTO roles(id,code,name) VALUES (:id,'admin','admin')",
                {"id": ids["role"]},
            )
            role_id = ids["role"]
        _execute(
            release_db,
            "INSERT INTO user_roles(id,user_id,role_id,scope_type) VALUES "
            "(:id,:user,:role,'system')",
            {"id": str(uuid4()), "user": ids["admin"], "role": role_id},
        )
        _execute(
            release_db,
            "INSERT INTO courses(id,code,title,status,created_at) VALUES "
            "(:id,'EXAM-TEST','Exam test','active',CURRENT_TIMESTAMP)",
            {"id": ids["course"]},
        )
        for version, status, workbook, assets, version_report in (
            (ids["current"], "published", "1" * 64, "2" * 64, "{}"),
            (ids["exam_old"], "published", "3" * 64, "4" * 64, report),
            (ids["exam_new"], "staging", "5" * 64, "6" * 64, report),
        ):
            _execute(
                release_db,
                "INSERT INTO content_versions(id,label,workbook_sha256,assets_sha256,"
                "source_workbook,source_assets,status,validation_status,validation_report,"
                "teacher_approved,created_at) VALUES (:id,:id,:workbook,:assets,'w','a',"
                ":status,'ready',:report,false,CURRENT_TIMESTAMP)",
                {
                    "id": version,
                    "workbook": workbook,
                    "assets": assets,
                    "status": status,
                    "report": version_report,
                },
            )
        _execute(
            release_db,
            "UPDATE content_versions SET materialization_sha256="
            "content_api.materialization_sha256(id)",
        )
        _execute(
            release_db,
            "UPDATE courses SET current_content_version_id=:version WHERE id=:course",
            {"version": ids["current"], "course": ids["course"]},
        )
        _execute(
            release_db,
            "INSERT INTO course_path_content_bindings "
            "(id,course_id,path_type,content_version_id,status,bound_at,bound_by_user_id) VALUES "
            "(:current,:course,'course_current',:current_version,'active',CURRENT_TIMESTAMP,:admin),"
            "(:active,:course,'exam_408',:old,'active',CURRENT_TIMESTAMP,:admin),"
            "(:draft,:course,'exam_408',:new,'draft',CURRENT_TIMESTAMP,:admin)",
            {
                "current": ids["current_binding"],
                "course": ids["course"],
                "current_version": ids["current"],
                "active": ids["exam_active"],
                "old": ids["exam_old"],
                "draft": ids["exam_draft"],
                "new": ids["exam_new"],
                "admin": ids["admin"],
            },
        )
        materialization = release_db.scalar(
            text("SELECT materialization_sha256 FROM content_versions WHERE id=:id"),
            {"id": ids["exam_new"]},
        )

        statement = (
            "SELECT * FROM release_api.prepare_course_current_transition("
            ":operation,:release,:course,NULL,:active,:draft,:source,:target,"
            ":workbook,:assets,:materialization,NULL,:authorization,NULL,"
            "CURRENT_TIMESTAMP + INTERVAL '1 hour',:pair,:request)"
        )

        def parameters(operation: str, authorization: str, request: str, pair: str | None):
            return {
                "operation": operation,
                "release": operation + "-" + str(uuid4()),
                "course": ids["course"],
                "active": ids["exam_active"],
                "draft": ids["exam_draft"],
                "source": ids["exam_old"],
                "target": ids["exam_new"],
                "workbook": "5" * 64,
                "assets": "6" * 64,
                "materialization": materialization,
                "authorization": authorization,
                "pair": pair,
                "request": request,
            }

        def prepare(operation: str, authorization: str, request: str, pair: str | None):
            _execute(release_db, "SET LOCAL ROLE os_agent_release_prepare")
            _execute(
                release_db,
                "SELECT set_config('release_api.prepare_context', :context, true)",
                {
                    "context": json.dumps(
                        {
                            "publisher_user_id": ids["admin"],
                            "approved_by": "fixture-owner",
                            "authorization_sha256": authorization,
                        }
                    )
                },
            )
            result = _execute(
                release_db,
                statement,
                parameters(operation, authorization, request, pair),
            ).first()
            _execute(release_db, "RESET ROLE")
            return result

        def reject_prepare(expected: str, arguments: dict[str, object]) -> None:
            with release_db.begin_nested() as savepoint:
                _execute(release_db, "SET LOCAL ROLE os_agent_release_prepare")
                _execute(
                    release_db,
                    "SELECT set_config('release_api.prepare_context', :context, true)",
                    {
                        "context": json.dumps(
                            {
                                "publisher_user_id": ids["admin"],
                                "approved_by": "fixture-owner",
                                "authorization_sha256": arguments["authorization"],
                            }
                        )
                    },
                )
                with pytest.raises(Exception, match=expected):
                    _execute(release_db, statement, arguments)
                savepoint.rollback()

        def assert_unconsumed_and_current_unchanged() -> None:
            assert release_db.scalar(
                text(
                    "SELECT count(*) FROM release_consumptions AS consumption "
                    "JOIN release_prepared_authorizations AS prepared "
                    "ON prepared.id=consumption.prepared_authorization_id "
                    "WHERE prepared.course_id=:id"
                ),
                {"id": ids["course"]},
            ) == 0
            assert release_db.scalar(
                text("SELECT current_content_version_id FROM courses WHERE id=:id"),
                {"id": ids["course"]},
            ) == ids["current"]

        with release_db.begin_nested() as savepoint:
            mixed_report = json.dumps(
                {
                    **json.loads(report),
                    "content_origin": {
                        **json.loads(report)["content_origin"],
                        "kind": "wangdao_408",
                    },
                    "wangdao_408": {"package_type": "full_package"},
                }
            )
            _execute(
                release_db,
                "UPDATE content_versions SET validation_report=CAST(:report AS json) WHERE id=:id",
                {"id": ids["exam_new"], "report": mixed_report},
            )
            reject_prepare(
                "hash_mismatch",
                parameters("disable_exam_408", "a" * 63 + "1", "mixed-wangdao", None),
            )
            assert_unconsumed_and_current_unchanged()
            savepoint.rollback()

        with release_db.begin_nested() as savepoint:
            invalid_rights = json.dumps(
                {
                    **json.loads(report),
                    "content_origin": {
                        **json.loads(report)["content_origin"],
                        "rights_status": "unverified",
                    },
                }
            )
            _execute(
                release_db,
                "UPDATE content_versions SET validation_report=CAST(:report AS json) WHERE id=:id",
                {"id": ids["exam_new"], "report": invalid_rights},
            )
            reject_prepare(
                "hash_mismatch",
                parameters("disable_exam_408", "b" * 63 + "1", "invalid-rights", None),
            )
            assert_unconsumed_and_current_unchanged()
            savepoint.rollback()

        with release_db.begin_nested() as savepoint:
            _execute(
                release_db,
                "UPDATE content_versions SET materialization_sha256=:sha WHERE id=:id",
                {"id": ids["exam_new"], "sha": "0" * 64},
            )
            reject_prepare(
                "hash_mismatch",
                parameters("disable_exam_408", "c" * 63 + "1", "materialization-drift", None),
            )
            assert_unconsumed_and_current_unchanged()
            savepoint.rollback()

        cross_pair_id = str(uuid4())
        _execute(
            release_db,
            "INSERT INTO release_prepared_authorizations "
            "(id,operation,release_id,course_id,workbook_sha256,assets_sha256,"
            "materialization_sha256,authorization_sha256,request_id,state,receipt_json,"
            "receipt_sha256,created_at) VALUES "
            "(:id,'disable_course_current',:release,:course,:workbook,:assets,:materialization,"
            ":authorization,:request,'prepared','{}',:receipt,CURRENT_TIMESTAMP)",
            {
                "id": cross_pair_id,
                "release": "cross-path-" + str(uuid4()),
                "course": ids["course"],
                "workbook": "5" * 64,
                "assets": "6" * 64,
                "materialization": materialization,
                "authorization": "d" * 63 + "1",
                "request": "cross-path-disable",
                "receipt": "e" * 63 + "1",
            },
        )
        reject_prepare(
            "pair_invalid",
            parameters("publish_exam_408", "f" * 63 + "1", "cross-path-publish", cross_pair_id),
        )
        assert_unconsumed_and_current_unchanged()

        with release_db.begin_nested() as probe:
            probe_disable = prepare("disable_exam_408", "9" * 63 + "1", "probe-disable", None)
            probe_publish = prepare(
                "publish_exam_408", "a" * 63 + "2", "probe-publish", probe_disable[0]
            )
            _execute(
                release_db,
                "UPDATE content_versions SET materialization_sha256=:sha WHERE id=:id",
                {"id": ids["exam_new"], "sha": "0" * 64},
            )
            with release_db.begin_nested() as failed_execute:
                _execute(release_db, "SET LOCAL ROLE os_agent_release")
                with pytest.raises(Exception, match="hash_mismatch"):
                    _execute(
                        release_db,
                        "SELECT * FROM release_api.execute_course_current_transition("
                        ":id,:receipt,:request)",
                        {
                            "id": probe_publish[0],
                            "receipt": release_db.scalar(
                                text(
                                    "SELECT receipt_sha256 FROM "
                                    "release_prepared_authorizations WHERE id=:id"
                                ),
                                {"id": probe_publish[0]},
                            ),
                            "request": "probe-execute",
                        },
                    )
                failed_execute.rollback()
            assert_unconsumed_and_current_unchanged()
            probe.rollback()

        disabled = prepare("disable_exam_408", "7" * 64, "exam-disable", None)
        published = prepare("publish_exam_408", "8" * 64, "exam-publish", disabled[0])
        receipt = release_db.scalar(
            text("SELECT receipt_sha256 FROM release_prepared_authorizations WHERE id=:id"),
            {"id": published[0]},
        )
        _execute(release_db, "SET LOCAL ROLE os_agent_release")
        result = _execute(
            release_db,
            "SELECT * FROM release_api.execute_course_current_transition(:id,:receipt,:request)",
            {"id": published[0], "receipt": receipt, "request": "exam-publish-execute"},
        ).first()
        replay = _execute(
            release_db,
            "SELECT * FROM release_api.execute_course_current_transition(:id,:receipt,:request)",
            {"id": published[0], "receipt": receipt, "request": "exam-publish-execute"},
        ).first()
        _execute(release_db, "RESET ROLE")
        assert result[0] == "publish_exam_408" and result[4] == "consumed"
        assert replay[-1] is True
        assert release_db.scalar(
            text("SELECT current_content_version_id FROM courses WHERE id=:id"),
            {"id": ids["course"]},
        ) == ids["current"]
        assert release_db.scalar(
            text("SELECT status FROM course_path_content_bindings WHERE id=:id"),
            {"id": ids["current_binding"]},
        ) == "active"
        assert release_db.scalar(
            text("SELECT teacher_approved FROM content_versions WHERE id=:id"),
            {"id": ids["exam_new"]},
        ) is False
        assert release_db.scalar(
            text("SELECT state FROM release_prepared_authorizations WHERE id=:id"),
            {"id": disabled[0]},
        ) == "armed"
        _execute(
            release_db,
            "UPDATE release_prepared_authorizations SET expires_at="
            "CURRENT_TIMESTAMP - INTERVAL '1 hour' "
            "WHERE id=:id",
            {"id": disabled[0]},
        )
        _execute(
            release_db,
            "UPDATE content_versions SET validation_status='pending' WHERE id=:id",
            {"id": ids["exam_new"]},
        )
        _execute(release_db, "SET LOCAL ROLE os_agent_release")
        disabled_receipt = release_db.scalar(
            text("SELECT receipt_sha256 FROM release_prepared_authorizations WHERE id=:id"),
            {"id": disabled[0]},
        )
        stopped = _execute(
            release_db,
            "SELECT * FROM release_api.execute_course_current_transition(:id,:receipt,:request)",
            {"id": disabled[0], "receipt": disabled_receipt, "request": "exam-disable-execute"},
        ).first()
        _execute(release_db, "RESET ROLE")
        assert stopped[0] == "disable_exam_408" and stopped[4] == "consumed"
        assert release_db.scalar(
            text("SELECT current_content_version_id FROM courses WHERE id=:id"),
            {"id": ids["course"]},
        ) == ids["current"]
        assert release_db.scalar(
            text("SELECT status FROM course_path_content_bindings WHERE id=:id"),
            {"id": ids["current_binding"]},
        ) == "active"
        assert release_db.scalar(
            text("SELECT status FROM course_path_content_bindings WHERE id=:id"),
            {"id": ids["exam_draft"]},
        ) == "retired"


def test_authoritative_privilege_audit_and_column_drift_reinstall(release_db):
    audit = (
        Path(BOUNDARY)
        .with_name("privilege-audit.sql")
        .read_text()
        .replace("\\set ON_ERROR_STOP on", "")
    )
    with release_db.connection.driver_connection.cursor() as cursor:
        cursor.execute(audit)
    with release_db.begin_nested():
        release_db.execute(
            text("GRANT UPDATE (state) ON release_prepared_authorizations TO os_agent_release")
        )
        with release_db.begin_nested() as savepoint:
            with (
                pytest.raises(Exception, match="column DML"),
                release_db.connection.driver_connection.cursor() as cursor,
            ):
                cursor.execute(audit)
            savepoint.rollback()
        with release_db.connection.driver_connection.cursor() as cursor:
            cursor.execute(_sql(BOUNDARY))
            cursor.execute(audit)
        assert not release_db.scalar(
            text(
                "SELECT has_column_privilege('os_agent_release',"
                "'release_prepared_authorizations','state','UPDATE')"
            )
        )


@pytest.mark.parametrize(
    "statement,expected",
    [
        ("GRANT DELETE ON public.questions TO os_agent_release_prepare", "table DML"),
        ("GRANT CREATE ON SCHEMA public TO os_agent_release_prepare", "public CREATE"),
        (
            "CREATE FUNCTION release_api.fixture_extra() RETURNS int LANGUAGE sql AS 'SELECT 1'",
            "extra function execute",
        ),
    ],
)
def test_full_audit_rejects_extra_table_schema_and_function_privileges(
    release_db, statement, expected
):
    audit = (
        Path(BOUNDARY)
        .with_name("privilege-audit.sql")
        .read_text()
        .replace("\\set ON_ERROR_STOP on", "")
    )
    with release_db.begin_nested():
        release_db.execute(text(statement))
        with release_db.begin_nested() as savepoint:
            with (
                pytest.raises(Exception, match=expected),
                release_db.connection.driver_connection.cursor() as cursor,
            ):
                cursor.execute(audit)
            savepoint.rollback()
        with release_db.connection.driver_connection.cursor() as cursor:
            cursor.execute(_sql(BOUNDARY))
            cursor.execute(audit)
    assert not release_db.scalar(
        text(
            "SELECT has_function_privilege('os_agent_release_prepare', "
            "'release_api.execute_course_current_transition(text,text,text)', 'EXECUTE')"
        )
    )
    assert not release_db.scalar(
        text(
            "SELECT has_function_privilege('public', "
            "'release_api.prepare_course_current_transition(text,text,text,text,"
            "text,text,text,text,text,text,text,text,text,text,timestamptz,text,text)', "
            "'EXECUTE')"
        )
    )
