from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _normalized_sql(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_runtime_role_can_finish_qa_interactions() -> None:
    sql = _normalized_sql(ROOT / "infra/postgres/least-privilege.sql")

    assert (
        "GRANT UPDATE ( provider, model_name, output_text, structured_output, "
        "processing_status, result_type, attempt_count, processing_started_at, "
        "provider_request_ids, no_hit, review_status, error_code, updated_at ) "
        "ON ai_interactions TO os_agent_runtime;"
    ) in sql


def test_runtime_role_can_finish_idempotent_learning_position_write() -> None:
    sql = _normalized_sql(ROOT / "infra/postgres/least-privilege.sql")

    assert "GRANT UPDATE (payload) ON learning_events TO os_agent_runtime;" in sql
    assert (
        "GRANT UPDATE ( target, ordered_stage_source_ids, current_stage_source_id, "
        "current_knowledge_point_source_id, last_position, updated_at ) "
        "ON learning_paths TO os_agent_runtime;"
    ) in sql

    audit_sql = _normalized_sql(ROOT / "infra/postgres/privilege-audit.sql")
    assert (
        "has_column_privilege( 'os_agent_runtime', 'learning_paths', "
        "'status', 'UPDATE' )"
    ) in audit_sql
    for table, column in (
        ("learning_paths", "user_id"),
        ("learning_paths", "content_version_id"),
        ("learning_paths", "path_type"),
        ("learning_events", "user_id"),
        ("learning_events", "client_event_id"),
        ("ai_interactions", "user_id"),
        ("ai_interactions", "content_version_id"),
        ("ai_interactions", "course_id"),
        ("ai_interactions", "path_type"),
    ):
        assert (
            f"has_column_privilege( 'os_agent_runtime', '{table}', "
            f"'{column}', 'UPDATE' )"
        ) in audit_sql


def test_review_only_release_role_has_no_transition_or_mastery_dml() -> None:
    sql = _normalized_sql(ROOT / "infra/postgres/least-privilege.sql")

    assert (
        "GRANT SELECT ON roles, user_roles, courses, enrollments, content_versions, "
        "course_path_content_bindings, knowledge_points, "
        "knowledge_point_version_mappings, "
        "mastery_states, mastery_inheritance_records, mastery_inheritance_runs, "
        "mastery_inheritance_reviews, mastery_inheritance_review_dispositions, "
        "mastery_inheritance_recheck_assignments, content_revision_handoff_bindings, "
        "content_revision_handoff_consumptions, release_consumptions "
        "TO os_agent_release;"
    ) in sql
    assert (
        "GRANT SELECT (id, external_subject, display_name, status, created_at, "
        "deleted_at) ON users TO os_agent_release;"
    ) in sql
    assert (
        "GRANT SELECT ON content_assets, content_staging_rows, "
        "knowledge_relations, layered_contents, teaching_content_blocks, "
        "questions, question_governance, question_knowledge_points, rubrics, "
        "learning_stages, learning_stage_knowledge_points, stage_blueprints, "
        "remediation_routes TO os_agent_release;"
    ) in sql
    for forbidden in (
        "GRANT INSERT ON course_path_content_bindings TO os_agent_release;",
        "GRANT UPDATE (status) ON course_path_content_bindings TO os_agent_release;",
        "GRANT INSERT ON mastery_states, mastery_inheritance_records, "
        "mastery_inheritance_runs TO os_agent_release;",
        "GRANT SELECT, INSERT ON content_revision_handoff_consumptions "
        "TO os_agent_release;",
        "ON mastery_inheritance_runs TO os_agent_release;",
    ):
        assert forbidden not in sql

    audit_sql = _normalized_sql(ROOT / "infra/postgres/privilege-audit.sql")
    for table, privilege in (
        ("mastery_states", "INSERT"),
        ("mastery_inheritance_records", "INSERT"),
        ("mastery_inheritance_runs", "INSERT"),
    ):
        assert (
            f"has_table_privilege( 'os_agent_release', '{table}', '{privilege}' )"
        ) in audit_sql
    for table in ("courses", "enrollments", "mastery_states", "mastery_inheritance_records"):
        assert (
            f"has_table_privilege( 'os_agent_release', '{table}', 'UPDATE' )"
        ) in audit_sql


def test_runtime_role_can_only_append_teacher_inheritance_review_governance_records() -> None:
    sql = _normalized_sql(ROOT / "infra/postgres/least-privilege.sql")

    assert "mastery_inheritance_records, mastery_inheritance_reviews," in sql
    assert "mastery_inheritance_review_dispositions," in sql
    assert "mastery_inheritance_recheck_assignment_runs," in sql
    assert "mastery_inheritance_recheck_assignments," in sql
    assert (
        "GRANT INSERT ON mastery_inheritance_reviews, "
        "mastery_inheritance_review_dispositions, "
        "mastery_inheritance_recheck_assignment_runs, "
        "mastery_inheritance_recheck_assignments TO os_agent_runtime;"
    ) in sql
    assert (
        "GRANT UPDATE ( status, completed_at, completion_attempt_id, cancelled_at, "
        "cancellation_reason_code ) ON mastery_inheritance_recheck_assignments "
        "TO os_agent_runtime;"
    ) in sql

    audit_sql = _normalized_sql(ROOT / "infra/postgres/privilege-audit.sql")
    assert (
        "has_table_privilege( 'os_agent_runtime', "
        "'mastery_inheritance_reviews', 'INSERT' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_runtime', "
        "'mastery_inheritance_reviews', 'UPDATE' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_runtime', "
        "'mastery_inheritance_review_dispositions', 'INSERT' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_runtime', "
        "'mastery_inheritance_review_dispositions', 'UPDATE' )"
    ) in audit_sql
    for table in (
        "mastery_inheritance_recheck_assignment_runs",
        "mastery_inheritance_recheck_assignments",
    ):
        assert (
            f"has_table_privilege( 'os_agent_runtime', '{table}', 'SELECT' )"
        ) in audit_sql
        assert (
            f"has_table_privilege( 'os_agent_runtime', '{table}', 'INSERT' )"
        ) in audit_sql
        assert (
            f"has_table_privilege( 'os_agent_runtime', '{table}', 'UPDATE' )"
        ) in audit_sql
    for column in (
        "status",
        "completed_at",
        "completion_attempt_id",
        "cancelled_at",
        "cancellation_reason_code",
    ):
        assert (
            "has_column_privilege( 'os_agent_runtime', "
            f"'mastery_inheritance_recheck_assignments', '{column}', 'UPDATE' )"
        ) in audit_sql
    for column in (
        "user_id",
        "course_id",
        "target_content_version_id",
        "target_knowledge_point_source_id",
        "stage_source_id",
        "assigned_at",
    ):
        assert (
            "has_column_privilege( 'os_agent_runtime', "
            f"'mastery_inheritance_recheck_assignments', '{column}', 'UPDATE' )"
        ) in audit_sql


def test_review_only_release_role_cannot_cancel_recheck_assignments() -> None:
    sql = _normalized_sql(ROOT / "infra/postgres/least-privilege.sql")

    assert (
        "mastery_inheritance_reviews, mastery_inheritance_review_dispositions, "
        "mastery_inheritance_recheck_assignments, content_revision_handoff_bindings, "
        "content_revision_handoff_consumptions, release_consumptions "
        "TO os_agent_release;"
    ) in sql
    assert (
        "GRANT UPDATE (status, cancelled_at, cancellation_reason_code) "
        "ON mastery_inheritance_recheck_assignments TO os_agent_release;"
    ) not in sql

    audit_sql = _normalized_sql(ROOT / "infra/postgres/privilege-audit.sql")
    assert (
        "has_table_privilege( 'os_agent_release', "
        "'mastery_inheritance_recheck_assignments', 'UPDATE' )"
    ) in audit_sql


def test_content_role_can_append_handoffs_but_release_is_read_only() -> None:
    sql = _normalized_sql(ROOT / "infra/postgres/least-privilege.sql")

    assert (
        "GRANT INSERT ON content_revision_handoff_bindings, audit_events "
        "TO os_agent_content;"
    ) in sql
    assert "os_agent_content_revision_handoff_binding_guard" in sql
    assert (
        "content_revision_handoff_bindings, "
        "content_revision_handoff_consumptions, release_consumptions "
        "TO os_agent_release;"
    ) in sql
    assert (
        "GRANT SELECT, INSERT ON content_revision_handoff_consumptions "
        "TO os_agent_release;"
    ) not in sql

    audit_sql = _normalized_sql(ROOT / "infra/postgres/privilege-audit.sql")
    assert (
        "has_table_privilege( 'os_agent_content', "
        "'content_revision_handoff_bindings', 'INSERT' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_content', "
        "'content_revision_handoff_bindings', 'UPDATE' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_release', "
        "'content_revision_handoff_bindings', 'SELECT' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_release', "
        "'content_revision_handoff_bindings', 'INSERT' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_release', "
        "'content_revision_handoff_consumptions', 'INSERT' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_release', "
        "'content_revision_handoff_consumptions', 'UPDATE' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_runtime', "
        "'content_revision_handoff_consumptions', 'INSERT' )"
    ) in audit_sql
    assert (
        "has_table_privilege( 'os_agent_content', "
        "'content_revision_handoff_consumptions', 'INSERT' )"
    ) in audit_sql
    assert "os_agent_content_revision_handoff_binding_guard" in audit_sql


def test_content_role_cannot_bypass_review_or_approval_verifiers() -> None:
    sql = _normalized_sql(ROOT / "infra/postgres/least-privilege.sql")

    assert (
        "REVOKE INSERT, UPDATE, DELETE ON course_path_content_bindings FROM os_agent_content;"
    ) in sql
    assert (
        "REVOKE UPDATE (status) ON course_path_content_bindings "
        "FROM os_agent_content;"
    ) in sql
    assert (
        "REVOKE UPDATE (status, teacher_approved) ON content_versions FROM os_agent_content;"
    ) in sql
    assert "\\ir content-approval-boundary.sql" in sql
    assert "\\ir content-materialization.sql" in sql

    audit_sql = _normalized_sql(ROOT / "infra/postgres/privilege-audit.sql")
    assert (
        "OR has_table_privilege( 'os_agent_content', "
        "'course_path_content_bindings', 'INSERT' )"
    ) in audit_sql
    assert (
        "OR has_column_privilege( 'os_agent_content', "
        "'course_path_content_bindings', 'status', 'UPDATE' )"
    ) in audit_sql


def test_wangdao_tables_have_narrow_runtime_authoring_and_backup_rights() -> None:
    sql = _normalized_sql(ROOT / "infra/postgres/least-privilege.sql")
    audit_sql = _normalized_sql(ROOT / "infra/postgres/privilege-audit.sql")

    assert "course_path_content_bindings, teaching_content_blocks" in sql
    assert (
        "learning_stage_knowledge_points, stage_blueprints, remediation_routes, "
        "teaching_content_blocks TO os_agent_content;"
    ) in sql
    assert "'teaching_content_blocks'" in sql
    for role, table, privilege in (
        ("os_agent_runtime", "course_path_content_bindings", "SELECT"),
        ("os_agent_runtime", "teaching_content_blocks", "SELECT"),
        ("os_agent_content", "teaching_content_blocks", "INSERT"),
        ("os_agent_content", "teaching_content_blocks", "UPDATE"),
        ("os_agent_content", "teaching_content_blocks", "DELETE"),
        ("os_agent_backup", "course_path_content_bindings", "SELECT"),
        ("os_agent_backup", "teaching_content_blocks", "SELECT"),
    ):
        assert (
            f"has_table_privilege( '{role}', '{table}', '{privilege}' )"
        ) in audit_sql
    for role in ("os_agent_runtime", "os_agent_content", "os_agent_release"):
        assert (
            f"has_table_privilege( '{role}', 'course_path_content_bindings', "
            "'INSERT' )"
        ) in audit_sql
