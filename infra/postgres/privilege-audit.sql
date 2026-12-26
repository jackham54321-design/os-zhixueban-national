\set ON_ERROR_STOP on

DO $audit$
DECLARE
    unsafe_role_count integer;
    membership_count integer;
    public_acl_count integer;
    trigger_count integer;
    authored_trigger_count integer;
    required_release_read text;
    identity_function_count integer;
    runtime_identity_execute_count integer;
    identity_execute_count integer;
BEGIN
    SELECT count(*) INTO unsafe_role_count
    FROM pg_roles
    WHERE rolname IN (
        'os_agent_runtime', 'os_agent_release', 'os_agent_provision',
        'os_agent_release_prepare',
        'os_agent_content', 'os_agent_privacy', 'os_agent_backup',
        'os_agent_maintenance', 'os_agent_identity'
    )
      AND (
          NOT rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole
          OR rolinherit OR rolreplication OR rolbypassrls
      );
    IF unsafe_role_count <> 0 THEN
        RAISE EXCEPTION 'application role attributes are unsafe';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'os_agent_identity_owner'
          AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb
          AND NOT rolcreaterole AND NOT rolinherit AND NOT rolreplication
          AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION 'identity owner role attributes are unsafe';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'os_agent_release_transition_owner'
          AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb
          AND NOT rolcreaterole AND NOT rolinherit AND NOT rolreplication
          AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION 'release transition owner role attributes are unsafe';
    END IF;

    SELECT count(*) INTO membership_count
    FROM pg_auth_members member
    JOIN pg_roles child ON child.oid = member.member
    JOIN pg_roles parent ON parent.oid = member.roleid
    WHERE child.rolname IN (
        'os_agent_runtime', 'os_agent_release', 'os_agent_provision',
        'os_agent_release_prepare', 'os_agent_release_transition_owner',
        'os_agent_content', 'os_agent_privacy', 'os_agent_backup',
        'os_agent_maintenance', 'os_agent_identity',
        'os_agent_identity_owner'
    )
       OR parent.rolname IN (
            'os_agent_runtime', 'os_agent_release', 'os_agent_provision',
            'os_agent_release_prepare', 'os_agent_release_transition_owner',
            'os_agent_content', 'os_agent_privacy', 'os_agent_backup',
        'os_agent_maintenance', 'os_agent_identity',
        'os_agent_identity_owner'
    );
    IF membership_count <> 0 THEN
        RAISE EXCEPTION 'application roles retain inherited memberships';
    END IF;

    SELECT count(*) INTO public_acl_count
    FROM pg_class relation
    JOIN pg_namespace namespace ON namespace.oid = relation.relnamespace
    CROSS JOIN LATERAL aclexplode(
        coalesce(relation.relacl, acldefault('r', relation.relowner))
    ) acl
    WHERE namespace.nspname = 'public'
      AND relation.relkind IN ('r', 'p', 'S')
      AND acl.grantee = 0;
    IF public_acl_count <> 0 THEN
        RAISE EXCEPTION 'PUBLIC retains table or sequence privileges';
    END IF;

    IF has_column_privilege(
        'os_agent_runtime', 'content_versions', 'status', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_runtime', 'release_consumptions', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'users', 'SELECT'
    ) OR has_column_privilege(
        'os_agent_runtime', 'users', 'status', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'users', 'id', 'SELECT'
    ) OR has_column_privilege(
        'os_agent_runtime', 'users', 'email', 'SELECT'
    ) OR has_column_privilege(
        'os_agent_runtime', 'users', 'password_hash', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'access_tokens', 'SELECT'
    ) OR has_column_privilege(
        'os_agent_runtime', 'access_tokens', 'token_digest', 'SELECT'
    ) THEN
        RAISE EXCEPTION 'runtime release or identity privileges are unsafe';
    END IF;
    IF has_table_privilege(
        'os_agent_runtime', 'email_verification_codes', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'email_verification_codes', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'email_verification_codes', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_runtime', 'access_tokens', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'users', 'INSERT'
    ) OR has_column_privilege(
        'os_agent_runtime', 'users', 'password_hash', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_runtime', 'roles', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'user_roles', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'enrollments', 'INSERT'
    ) THEN
        RAISE EXCEPTION 'runtime retains public identity mutation privileges';
    END IF;
    IF has_any_column_privilege('os_agent_runtime', 'student_roster_entries', 'SELECT')
       OR has_any_column_privilege('os_agent_identity', 'student_roster_entries', 'SELECT')
       OR has_table_privilege('os_agent_runtime', 'student_roster_entries', 'INSERT')
       OR has_any_column_privilege('os_agent_runtime', 'student_roster_entries', 'UPDATE')
       OR has_column_privilege('os_agent_privacy', 'student_roster_entries', 'full_name', 'SELECT')
       OR has_column_privilege('os_agent_privacy', 'student_roster_entries', 'student_number', 'SELECT')
       OR NOT has_column_privilege('os_agent_privacy', 'student_roster_entries', 'bound_user_id', 'SELECT')
       OR has_column_privilege('os_agent_provision', 'student_roster_entries', 'bound_user_id', 'INSERT')
       OR has_any_column_privilege('os_agent_provision', 'student_roster_entries', 'UPDATE')
    THEN
        RAISE EXCEPTION 'student roster table privileges are unsafe';
    END IF;
    SELECT count(*) INTO identity_function_count
    FROM pg_proc function_row
    JOIN pg_namespace namespace ON namespace.oid = function_row.pronamespace
    JOIN pg_roles owner_role ON owner_role.oid = function_row.proowner
    WHERE namespace.nspname = 'identity_api'
      AND function_row.prosecdef
      AND function_row.proconfig = ARRAY['search_path=pg_catalog']
      AND owner_role.rolname = 'os_agent_identity_owner';
    SELECT count(*) INTO runtime_identity_execute_count
    FROM pg_proc function_row
    JOIN pg_namespace namespace ON namespace.oid = function_row.pronamespace
    WHERE namespace.nspname = 'identity_api'
      AND has_function_privilege(
          'os_agent_runtime', function_row.oid, 'EXECUTE'
      );
    SELECT count(*) INTO identity_execute_count
    FROM pg_proc function_row
    JOIN pg_namespace namespace ON namespace.oid = function_row.pronamespace
    WHERE namespace.nspname = 'identity_api'
      AND has_function_privilege(
          'os_agent_identity', function_row.oid, 'EXECUTE'
      );
    IF identity_function_count <> 21
       OR runtime_identity_execute_count <> 6
       OR identity_execute_count <> 18
       OR NOT has_function_privilege(
           'os_agent_runtime',
           'identity_api.authenticate_access_token(text,boolean)', 'EXECUTE'
       )
       OR NOT has_function_privilege(
           'os_agent_runtime',
           'identity_api.lock_and_validate_token_subject(text,text)', 'EXECUTE'
       )
       OR NOT has_function_privilege(
           'os_agent_runtime',
           'identity_api.revoke_authenticated_subject_tokens(text,text,text)',
           'EXECUTE'
       )
       OR has_function_privilege(
           'os_agent_runtime',
           'identity_api.issue_login_token(text,text,text,smallint,text)',
           'EXECUTE'
       )
       OR NOT has_function_privilege(
           'os_agent_identity',
           'identity_api.issue_login_token(text,text,text,smallint,text)',
           'EXECUTE'
       )
       OR NOT has_function_privilege(
           'os_agent_runtime', 'identity_api.student_roster_course_active(text)', 'EXECUTE'
       )
       OR NOT has_function_privilege(
           'os_agent_runtime', 'identity_api.student_roster_bound(text,text,text)', 'EXECUTE'
       )
       OR NOT has_function_privilege(
           'os_agent_runtime',
           'identity_api.teacher_cohort_roster_identities(text,text,text,text,text[])', 'EXECUTE'
       )
       OR has_function_privilege(
           'os_agent_runtime',
           'identity_api.teacher_cohort_roster_identities(text,text,text,text,text[],text,text)', 'EXECUTE'
       )
       OR has_function_privilege(
           'os_agent_runtime',
           'identity_api.teacher_roster_identities(text,text,text,text[],text,text)', 'EXECUTE'
       )
       OR has_function_privilege(
           'os_agent_identity',
           'identity_api.teacher_roster_identities(text,text,text,text[],text,text)', 'EXECUTE'
       )
       OR has_function_privilege(
           'os_agent_identity',
           'identity_api.teacher_cohort_roster_identities(text,text,text,text,text[])', 'EXECUTE'
       )
       OR has_table_privilege('os_agent_runtime', 'teacher_progress_cohort_grants', 'INSERT, UPDATE, DELETE')
       OR has_table_privilege('os_agent_identity', 'teacher_progress_cohort_grants', 'INSERT, UPDATE, DELETE')
       OR NOT has_table_privilege('os_agent_runtime', 'teacher_progress_cohort_grants', 'SELECT')
       OR NOT has_table_privilege('os_agent_identity_owner', 'teacher_progress_cohort_grants', 'SELECT')
       OR NOT has_table_privilege('os_agent_backup', 'teacher_progress_cohort_grants', 'SELECT')
       OR NOT has_table_privilege('os_agent_backup', 'teacher_disclosure_consents', 'SELECT')
       OR NOT has_table_privilege('os_agent_identity_owner', 'teacher_disclosure_consents', 'SELECT')
       OR has_table_privilege('os_agent_identity', 'teacher_disclosure_consents', 'SELECT, INSERT, UPDATE, DELETE')
       OR has_table_privilege('os_agent_runtime', 'teacher_disclosure_consents', 'SELECT, INSERT, UPDATE, DELETE')
       OR has_column_privilege('os_agent_runtime', 'teacher_disclosure_consents', 'user_id', 'UPDATE')
       OR has_column_privilege('os_agent_runtime', 'teacher_disclosure_consents', 'course_id', 'UPDATE')
       OR has_function_privilege(
           'os_agent_runtime', 'identity_api.bind_student_roster(text,text,text,text,text,text,text)',
           'EXECUTE'
       )
       OR has_function_privilege(
           'os_agent_runtime',
           'identity_api.register_student_matched(text,text,text,text,text,smallint,text,text,text,text,text,text)',
           'EXECUTE'
       ) THEN
        RAISE EXCEPTION 'identity function privileges are unavailable or unsafe';
    END IF;
    IF EXISTS (
        SELECT 1
        FROM pg_proc function_row
        JOIN pg_namespace namespace ON namespace.oid = function_row.pronamespace
        CROSS JOIN LATERAL aclexplode(
            coalesce(
                function_row.proacl,
                acldefault('f', function_row.proowner)
            )
        ) acl
        WHERE namespace.nspname = 'identity_api'
          AND acl.grantee = 0
          AND acl.privilege_type = 'EXECUTE'
    ) OR EXISTS (
        SELECT 1 FROM information_schema.role_table_grants
        WHERE grantee = 'os_agent_identity'
    ) OR has_schema_privilege('os_agent_identity', 'public', 'CREATE')
       OR has_schema_privilege('os_agent_identity', 'identity_api', 'CREATE') THEN
        RAISE EXCEPTION 'identity login role or PUBLIC retains unsafe privileges';
    END IF;
    IF has_column_privilege(
        'os_agent_runtime', 'question_attempts', 'response', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'question_attempts', 'result_snapshot', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_runtime', 'learning_events', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'learning_events', 'payload', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'learning_events', 'event_type', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'learning_events', 'user_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'learning_events', 'client_event_id', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'runtime DML privileges are broader or narrower than required';
    END IF;
    IF NOT has_table_privilege('os_agent_runtime', 'exam_practice_attempts', 'SELECT')
       OR NOT has_table_privilege('os_agent_runtime', 'exam_practice_attempts', 'INSERT')
       OR NOT has_table_privilege('os_agent_runtime', 'exam_practice_draft_revisions', 'INSERT')
       OR NOT has_table_privilege('os_agent_runtime', 'exam_practice_submissions', 'INSERT')
       OR NOT has_table_privilege('os_agent_runtime', 'exam_practice_review_items', 'INSERT')
       OR NOT has_column_privilege('os_agent_runtime', 'exam_practice_attempts', 'answer_drafts', 'UPDATE')
       OR NOT has_column_privilege('os_agent_runtime', 'exam_practice_submissions', 'self_reviews', 'UPDATE')
       OR NOT has_column_privilege('os_agent_runtime', 'exam_practice_review_items', 'status', 'UPDATE')
       OR has_table_privilege('os_agent_runtime', 'exam_practice_submissions', 'UPDATE')
       OR has_column_privilege('os_agent_runtime', 'exam_practice_submissions', 'answers_snapshot', 'UPDATE')
       OR has_column_privilege('os_agent_runtime', 'exam_practice_submissions', 'result_snapshot', 'UPDATE')
       OR has_column_privilege('os_agent_runtime', 'exam_practice_submissions', 'fingerprint', 'UPDATE')
       OR has_column_privilege('os_agent_runtime', 'exam_practice_draft_revisions', 'answers', 'UPDATE')
       OR has_column_privilege('os_agent_runtime', 'exam_practice_attempts', 'user_id', 'UPDATE')
       OR has_column_privilege('os_agent_runtime', 'exam_practice_attempts', 'content_version_id', 'UPDATE')
       OR has_column_privilege('os_agent_runtime', 'exam_practice_attempts', 'binding_id', 'UPDATE') THEN
        RAISE EXCEPTION 'runtime native training immutability privileges unsafe';
    END IF;
    IF NOT has_column_privilege('os_agent_privacy', 'email_verification_codes', 'user_id', 'SELECT')
       OR has_column_privilege('os_agent_privacy', 'email_verification_codes', 'email', 'SELECT')
       OR has_column_privilege('os_agent_privacy', 'email_verification_codes', 'code_digest', 'SELECT')
       OR has_table_privilege('os_agent_privacy', 'email_verification_codes', 'DELETE')
       OR NOT has_column_privilege('os_agent_privacy', 'exam_practice_attempts', 'user_id', 'SELECT')
       OR NOT has_column_privilege('os_agent_privacy', 'exam_practice_draft_revisions', 'user_id', 'SELECT')
       OR NOT has_column_privilege('os_agent_privacy', 'exam_practice_submissions', 'user_id', 'SELECT')
       OR NOT has_column_privilege('os_agent_privacy', 'exam_practice_review_items', 'user_id', 'SELECT')
       OR has_column_privilege('os_agent_privacy', 'exam_practice_attempts', 'answer_drafts', 'SELECT')
       OR has_column_privilege('os_agent_privacy', 'exam_practice_submissions', 'answers_snapshot', 'SELECT')
       OR has_column_privilege('os_agent_privacy', 'exam_practice_submissions', 'self_reviews', 'SELECT')
       OR has_column_privilege('os_agent_privacy', 'exam_practice_review_items', 'reason', 'SELECT') THEN
        RAISE EXCEPTION 'privacy native training identifier-only privileges unsafe';
    END IF;
    IF NOT has_column_privilege(
        'os_agent_runtime', 'ai_interactions', 'processing_status', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'ai_interactions', 'provider_request_ids', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'ai_interactions', 'updated_at', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'ai_interactions', 'input_hash', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'ai_interactions', 'user_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'ai_interactions', 'content_version_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'ai_interactions', 'course_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'ai_interactions', 'path_type', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'learning_paths',
        'current_knowledge_point_source_id', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'learning_paths', 'last_position', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'learning_paths', 'course_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'learning_paths', 'status', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'learning_paths', 'user_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'learning_paths', 'content_version_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'learning_paths', 'path_type', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'runtime workflow privileges are incomplete or unsafe';
    END IF;
    IF NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_records', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_reviews', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_reviews', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_reviews', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_reviews',
        'reviewed_by_user_id', 'UPDATE'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_review_dispositions', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_review_dispositions', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_review_dispositions', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_review_dispositions',
        'review_id', 'UPDATE'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignment_runs', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignment_runs', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignment_runs', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignment_runs',
        'review_disposition_id', 'UPDATE'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'user_id', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'status', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'completed_at', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'completion_attempt_id', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'cancelled_at', 'UPDATE'
    ) OR NOT has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'cancellation_reason_code', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'course_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'target_content_version_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'target_knowledge_point_source_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'stage_source_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_runtime', 'mastery_inheritance_recheck_assignments',
        'assigned_at', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'runtime mastery inheritance review privileges are incomplete or unsafe';
    END IF;
    IF has_column_privilege(
        'os_agent_release', 'content_versions', 'status', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_release', 'release_consumptions', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_release', 'course_path_content_bindings', 'INSERT'
    ) OR has_column_privilege(
        'os_agent_release', 'course_path_content_bindings', 'status', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'course_path_content_bindings', 'course_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'course_path_content_bindings',
        'content_version_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'course_path_content_bindings', 'path_type', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_release', 'course_path_content_bindings', 'DELETE'
    ) THEN
        RAISE EXCEPTION 'review-only release role retains transition DML';
    END IF;
    FOREACH required_release_read IN ARRAY ARRAY[
        'content_assets', 'content_staging_rows', 'knowledge_points',
        'knowledge_relations', 'layered_contents', 'teaching_content_blocks',
        'questions', 'question_governance', 'question_knowledge_points',
        'rubrics', 'learning_stages', 'learning_stage_knowledge_points',
        'stage_blueprints', 'remediation_routes'
    ] LOOP
        IF NOT has_table_privilege(
            'os_agent_release', required_release_read, 'SELECT'
        ) THEN
            RAISE EXCEPTION 'release role cannot read materialization table %',
                required_release_read;
        END IF;
    END LOOP;
    IF has_table_privilege(
        'os_agent_release', 'mastery_states', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_release', 'mastery_inheritance_records', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_release', 'mastery_inheritance_runs', 'INSERT'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_runs', 'completed_at', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_release', 'courses', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_release', 'enrollments', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_release', 'mastery_states', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_release', 'mastery_inheritance_records', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_runs', 'actor_user_id', 'UPDATE'
    ) OR NOT has_table_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments',
        'user_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments',
        'course_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments',
        'target_content_version_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments',
        'target_knowledge_point_source_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments',
        'stage_source_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments',
        'assigned_at', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments',
        'completed_at', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_release', 'mastery_inheritance_recheck_assignments',
        'completion_attempt_id', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'review-only release mastery privileges are unsafe';
    END IF;
    IF has_column_privilege(
        'os_agent_provision', 'question_attempts', 'response', 'SELECT'
    ) OR has_column_privilege(
        'os_agent_privacy', 'question_attempts', 'response', 'SELECT'
    ) THEN
        RAISE EXCEPTION 'operator role can read learning responses';
    END IF;
    IF NOT has_table_privilege(
        'os_agent_provision', 'users', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_provision', 'roles', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_provision', 'user_roles', 'INSERT'
    ) OR NOT has_table_privilege(
        'os_agent_provision', 'courses', 'INSERT'
    ) OR NOT has_table_privilege(
        'os_agent_provision', 'enrollments', 'INSERT'
    ) OR NOT has_table_privilege(
        'os_agent_provision', 'access_tokens', 'INSERT'
    ) OR NOT has_column_privilege(
        'os_agent_provision', 'access_tokens', 'status', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'provision role lacks required narrow identity privileges';
    END IF;
    IF NOT has_column_privilege(
        'os_agent_privacy', 'data_deletion_requests', 'user_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_privacy',
        'data_deletion_requests',
        'subject_tombstone_sha256',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION 'privacy tombstone mutation privileges are invalid';
    END IF;
    IF NOT has_column_privilege(
        'os_agent_privacy', 'audit_events', 'resource_id', 'SELECT'
    ) OR NOT has_column_privilege(
        'os_agent_privacy', 'audit_events', 'resource_id', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'privacy role cannot scrub audit user references';
    END IF;
    IF has_column_privilege(
        'os_agent_provision', 'content_versions', 'status', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_backup', 'content_versions', 'INSERT'
    ) THEN
        RAISE EXCEPTION 'provision or backup role has mutation privilege';
    END IF;
    IF has_table_privilege(
        'os_agent_provision', 'roles', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_provision', 'user_roles', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_provision', 'enrollments', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'provision role retains broad identity mutation';
    END IF;
    IF has_table_privilege(
        'os_agent_runtime', 'rate_limit_windows', 'DELETE'
    ) OR NOT has_table_privilege(
        'os_agent_maintenance', 'rate_limit_windows', 'DELETE'
    ) OR NOT has_table_privilege(
        'os_agent_maintenance', 'audit_events', 'DELETE'
    ) OR has_table_privilege(
        'os_agent_maintenance', 'users', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_maintenance', 'content_versions', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'maintenance retention privileges are unsafe';
    END IF;
    IF NOT has_table_privilege(
        'os_agent_content', 'content_revision_handoff_bindings', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_content', 'content_revision_handoff_bindings', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_content', 'content_revision_handoff_bindings', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_content', 'content_revision_handoff_bindings', 'DELETE'
    ) OR NOT has_table_privilege(
        'os_agent_content', 'mastery_inheritance_review_dispositions', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_content', 'mastery_inheritance_review_dispositions', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_content', 'courses', 'UPDATE'
    ) OR NOT has_table_privilege(
        'os_agent_release', 'content_revision_handoff_bindings', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_release', 'content_revision_handoff_bindings', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_release', 'content_revision_handoff_bindings', 'UPDATE'
    ) THEN
        RAISE EXCEPTION 'content revision handoff binding privileges are incomplete or unsafe';
    END IF;
    IF NOT has_table_privilege(
        'os_agent_release', 'content_revision_handoff_consumptions', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_release', 'content_revision_handoff_consumptions', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_release', 'content_revision_handoff_consumptions', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_release', 'content_revision_handoff_consumptions', 'DELETE'
    ) OR has_table_privilege(
        'os_agent_runtime', 'content_revision_handoff_consumptions', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_content', 'content_revision_handoff_consumptions', 'INSERT'
    ) THEN
        RAISE EXCEPTION 'content revision handoff consumption privileges are incomplete or unsafe';
    END IF;

    IF NOT has_table_privilege(
        'os_agent_runtime', 'course_path_content_bindings', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_runtime', 'teaching_content_blocks', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'course_path_content_bindings', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_runtime', 'course_path_content_bindings', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_runtime', 'course_path_content_bindings', 'DELETE'
    ) OR NOT has_table_privilege(
        'os_agent_content', 'course_path_content_bindings', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_content', 'course_path_content_bindings', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_content', 'course_path_content_bindings', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_content', 'course_path_content_bindings', 'status', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_content', 'course_path_content_bindings', 'course_id', 'UPDATE'
    ) OR has_column_privilege(
        'os_agent_content', 'course_path_content_bindings',
        'content_version_id', 'UPDATE'
    ) OR has_table_privilege(
        'os_agent_content', 'course_path_content_bindings', 'DELETE'
    ) OR NOT has_table_privilege(
        'os_agent_release', 'course_path_content_bindings', 'SELECT'
    ) OR has_table_privilege(
        'os_agent_release', 'course_path_content_bindings', 'INSERT'
    ) OR has_table_privilege(
        'os_agent_release', 'course_path_content_bindings', 'DELETE'
    ) OR NOT has_table_privilege(
        'os_agent_content', 'teaching_content_blocks', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_content', 'teaching_content_blocks', 'INSERT'
    ) OR NOT has_table_privilege(
        'os_agent_content', 'teaching_content_blocks', 'UPDATE'
    ) OR NOT has_table_privilege(
        'os_agent_content', 'teaching_content_blocks', 'DELETE'
    ) OR NOT has_table_privilege(
        'os_agent_backup', 'course_path_content_bindings', 'SELECT'
    ) OR NOT has_table_privilege(
        'os_agent_backup', 'teaching_content_blocks', 'SELECT'
    ) THEN
        RAISE EXCEPTION 'independent path table privileges are incomplete or unsafe';
    END IF;

    SELECT count(*) INTO trigger_count
    FROM pg_trigger trigger
    JOIN pg_class relation ON relation.oid = trigger.tgrelid
    WHERE relation.relname = 'content_versions'
      AND trigger.tgname = 'os_agent_release_transition_guard'
      AND trigger.tgenabled = 'O'
      AND NOT trigger.tgisinternal;
    IF trigger_count <> 1 THEN
        RAISE EXCEPTION 'release transition guard is missing or disabled';
    END IF;
    SELECT count(*) INTO authored_trigger_count
    FROM pg_trigger trigger
    JOIN pg_class relation ON relation.oid = trigger.tgrelid
    WHERE trigger.tgname IN (
        'os_agent_content_version_authoring_guard',
        'os_agent_authored_content_guard',
        'os_agent_question_link_guard'
    )
      AND trigger.tgenabled = 'O'
      AND NOT trigger.tgisinternal;
    IF authored_trigger_count <> 15 THEN
        RAISE EXCEPTION 'authored content immutability guards are incomplete';
    END IF;
    SELECT count(*) INTO trigger_count
    FROM pg_trigger trigger
    JOIN pg_class relation ON relation.oid = trigger.tgrelid
    WHERE relation.relname = 'content_revision_handoff_bindings'
      AND trigger.tgname = 'os_agent_content_revision_handoff_binding_guard'
      AND trigger.tgenabled = 'O'
      AND NOT trigger.tgisinternal;
    IF trigger_count <> 1 THEN
        RAISE EXCEPTION 'content revision handoff binding guard is missing or disabled';
    END IF;
    SELECT count(*) INTO trigger_count
    FROM pg_trigger trigger
    JOIN pg_class relation ON relation.oid = trigger.tgrelid
    WHERE relation.relname = 'course_path_content_bindings'
      AND trigger.tgname = 'os_agent_path_release_binding_guard'
      AND trigger.tgenabled = 'O'
      AND NOT trigger.tgisinternal;
    IF trigger_count <> 1 THEN
        RAISE EXCEPTION 'course path release binding guard is missing or disabled';
    END IF;
END
$audit$;

DO $content_audit$
DECLARE r record; f record; t text;
BEGIN
    IF (SELECT count(*) FROM pg_roles WHERE rolname IN ('os_agent_content_review','os_agent_content_review_owner',
        'os_agent_content_approval','os_agent_content_approval_owner')) <> 4
    THEN RAISE EXCEPTION 'content boundary roles missing'; END IF;
    FOR r IN SELECT * FROM pg_roles WHERE rolname IN ('os_agent_content_review','os_agent_content_review_owner',
        'os_agent_content_approval','os_agent_content_approval_owner')
    LOOP
        IF r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolinherit OR r.rolreplication OR r.rolbypassrls
           OR r.rolcanlogin <> (r.rolname IN ('os_agent_content_review','os_agent_content_approval'))
           OR EXISTS(SELECT 1 FROM pg_auth_members WHERE roleid=r.oid OR member=r.oid)
        THEN RAISE EXCEPTION 'unsafe content boundary role %',r.rolname; END IF;
    END LOOP;
    FOR f IN SELECT * FROM (VALUES
        ('content_api.bind_course_current_review(text,text,text,text)','os_agent_content_review_owner','os_agent_content_review'),
        ('content_api.bind_exam_408_review(text,text,text,text)','os_agent_content_review_owner','os_agent_content_review'),
        ('content_api.bind_review_internal(text,text,text,text,text)','os_agent_content_review_owner',NULL),
        ('content_api.approve_content_version(text,text,text,text,text,text,text)','os_agent_content_approval_owner','os_agent_content_approval')
    ) AS expected(signature,owner_name,caller)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_roles o ON o.oid=p.proowner
            WHERE p.oid=to_regprocedure(f.signature) AND p.prosecdef AND o.rolname=f.owner_name
              AND p.proconfig=ARRAY['search_path=pg_catalog']::text[])
        THEN RAISE EXCEPTION 'content boundary function definition drift: %',f.signature; END IF;
        FOR r IN SELECT unnest(ARRAY['os_agent_content_review','os_agent_content_approval',
            'os_agent_runtime','os_agent_content']) AS name
        LOOP
            IF has_function_privilege(r.name,f.signature,'EXECUTE') IS DISTINCT FROM (r.name IS NOT DISTINCT FROM f.caller)
            THEN RAISE EXCEPTION 'content boundary cross-role execute: % %',r.name,f.signature; END IF;
        END LOOP;
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace,
        LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) acl
        WHERE n.nspname='content_api' AND acl.grantee=0 AND acl.privilege_type='EXECUTE')
    THEN RAISE EXCEPTION 'PUBLIC content function execution'; END IF;
    FOR r IN SELECT unnest(ARRAY['os_agent_content_review','os_agent_content_approval']) AS name LOOP
        IF has_schema_privilege(r.name,'content_api','CREATE') OR has_schema_privilege(r.name,'public','CREATE')
           OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='public' AND c.relkind IN ('r','p') AND
                 (has_table_privilege(r.name,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
                  OR has_any_column_privilege(r.name,c.oid,'INSERT,UPDATE,REFERENCES')))
           OR EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
               WHERE n.nspname='content_api' AND has_function_privilege(r.name,p.oid,'EXECUTE')
                 AND p.oid IS DISTINCT FROM to_regprocedure('content_api.approve_content_version(text,text,text,text,text,text,text)')
                 AND p.oid IS DISTINCT FROM to_regprocedure('content_api.bind_course_current_review(text,text,text,text)')
                 AND p.oid IS DISTINCT FROM to_regprocedure('content_api.bind_exam_408_review(text,text,text,text)'))
        THEN RAISE EXCEPTION 'content verifier has raw mutation or extra execute: %',r.name; END IF;
    END LOOP;
    IF has_column_privilege('os_agent_content','content_versions','teacher_approved','UPDATE')
       OR has_column_privilege('os_agent_content','content_versions','status','UPDATE')
    THEN RAISE EXCEPTION 'content author retains approval bypass'; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_proc p
        WHERE p.oid=to_regprocedure('content_api.guard_content_authoring()')
          AND NOT p.prosecdef AND p.proconfig=ARRAY['search_path=pg_catalog']::text[])
    THEN RAISE EXCEPTION 'content freeze function execution context drift'; END IF;
    FOREACH t IN ARRAY ARRAY['content_versions','content_assets','content_staging_rows','knowledge_points',
        'knowledge_relations','layered_contents','teaching_content_blocks','questions','question_governance',
        'rubrics','learning_stages','learning_stage_knowledge_points','stage_blueprints',
        'remediation_routes','question_knowledge_points']
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_trigger x WHERE x.tgrelid=to_regclass('public.'||t)
            AND x.tgname='os_agent_content_review_freeze' AND x.tgenabled='O' AND x.tgtype=31
            AND x.tgfoid=to_regprocedure('content_api.guard_content_authoring()'))
        THEN RAISE EXCEPTION 'content freeze trigger missing or disabled: %',t; END IF;
    END LOOP;
END
$content_audit$;

DO $prepared_release_audit$
DECLARE
    function_row record;
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN (VALUES ('os_agent_release_prepare'),('os_agent_release')) r(name)
        WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
          AND has_table_privilege(r.name,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
    ) THEN RAISE EXCEPTION 'prepared transition caller retains table DML'; END IF;
    IF has_schema_privilege('os_agent_release_prepare','public','CREATE')
       OR has_schema_privilege('os_agent_release','public','CREATE')
    THEN RAISE EXCEPTION 'prepared transition caller has public CREATE'; END IF;
    IF EXISTS (
        SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        CROSS JOIN (VALUES ('os_agent_release_prepare'),('os_agent_release')) r(name)
        WHERE n.nspname='release_api' AND has_function_privilege(r.name,p.oid,'EXECUTE')
          AND NOT (
            (r.name='os_agent_release' AND p.oid=to_regprocedure(
                'release_api.execute_course_current_transition(text,text,text)'))
            OR (r.name='os_agent_release_prepare' AND p.oid IN (
                to_regprocedure('release_api.prepare_course_current_transition(text,text,text,text,text,text,text,text,text,text,text,text,text,text,timestamptz,text,text)'),
                to_regprocedure('release_api.cancel_course_current_transition(text,text)')))
          )
    ) THEN RAISE EXCEPTION 'prepared transition caller has extra function execute'; END IF;
    IF EXISTS (
        SELECT 1 FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN LATERAL aclexplode(a.attacl) x
        JOIN pg_roles r ON r.oid=x.grantee
        WHERE n.nspname='public' AND a.attnum>0 AND NOT a.attisdropped
          AND r.rolname IN ('os_agent_release_prepare','os_agent_release')
          AND x.privilege_type IN ('INSERT','UPDATE','REFERENCES')
    ) THEN RAISE EXCEPTION 'prepared transition caller retains column DML'; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='os_agent_release_transition_owner'
        AND NOT rolcanlogin AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
        AND NOT rolinherit AND NOT rolreplication AND NOT rolbypassrls)
    THEN RAISE EXCEPTION 'prepared transition owner attributes are unsafe'; END IF;
    FOR function_row IN SELECT * FROM (VALUES
        ('release_api.prepare_course_current_transition(text,text,text,text,text,text,text,text,text,text,text,text,text,text,timestamptz,text,text)'::text,
         'os_agent_release_prepare'),
        ('release_api.execute_course_current_transition(text,text,text)'::text,
         'os_agent_release'),
        ('release_api.cancel_course_current_transition(text,text)'::text,
         'os_agent_release_prepare')
    ) AS expected(signature, caller)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_roles o ON o.oid=p.proowner
            WHERE p.oid=to_regprocedure(function_row.signature) AND p.prosecdef
              AND o.rolname='os_agent_release_transition_owner'
              AND p.proconfig=ARRAY['search_path=pg_catalog, public']::text[])
        THEN RAISE EXCEPTION 'prepared transition function drift: %',function_row.signature; END IF;
        IF NOT has_function_privilege(function_row.caller,function_row.signature,'EXECUTE')
        THEN RAISE EXCEPTION 'prepared transition caller lacks execute: %',function_row.signature; END IF;
        IF has_function_privilege(
            CASE WHEN function_row.caller='os_agent_release' THEN 'os_agent_release_prepare'
                 ELSE 'os_agent_release' END,
            function_row.signature,'EXECUTE')
        THEN RAISE EXCEPTION 'prepared transition cross-role execute: %',function_row.signature; END IF;
        IF EXISTS (SELECT 1 FROM pg_proc p
            CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) x
            WHERE p.oid=to_regprocedure(function_row.signature)
              AND x.grantee=0 AND x.privilege_type='EXECUTE')
        THEN RAISE EXCEPTION 'PUBLIC can execute prepared transition'; END IF;
    END LOOP;
    IF has_table_privilege('os_agent_release_prepare','release_prepared_authorizations','INSERT')
       OR has_table_privilege('os_agent_release_prepare','release_prepared_authorizations','UPDATE')
       OR has_table_privilege('os_agent_release','release_prepared_authorizations','INSERT')
       OR has_table_privilege('os_agent_release','release_prepared_authorizations','UPDATE')
       OR has_table_privilege('os_agent_release','release_consumptions','INSERT')
    THEN RAISE EXCEPTION 'prepared transition login retains table DML'; END IF;
    IF NOT has_column_privilege('os_agent_release_prepare','release_prepared_authorizations','receipt_json','SELECT')
       OR NOT has_column_privilege('os_agent_release','release_prepared_authorizations','receipt_sha256','SELECT')
       OR has_schema_privilege('os_agent_release_prepare','release_api','CREATE')
       OR has_schema_privilege('os_agent_release','release_api','CREATE')
    THEN RAISE EXCEPTION 'prepared receipt read boundary is unsafe'; END IF;
END
$prepared_release_audit$;

DO $qa_metric_projection_audit$
DECLARE
    field_name text;
BEGIN
    IF has_table_privilege('os_agent_runtime', 'content_review_qa_authorizations', 'SELECT')
       OR has_table_privilege('os_agent_runtime', 'content_review_qa_authorizations', 'INSERT')
       OR has_table_privilege('os_agent_runtime', 'content_review_qa_authorizations', 'UPDATE')
       OR has_table_privilege('os_agent_runtime', 'content_review_qa_authorizations', 'DELETE')
    THEN RAISE EXCEPTION 'runtime QA metric projection has table-wide privileges'; END IF;
    FOR field_name IN
        SELECT attname::text FROM pg_attribute
        WHERE attrelid='public.content_review_qa_authorizations'::regclass
          AND attnum > 0 AND NOT attisdropped
    LOOP
        IF has_column_privilege('os_agent_runtime', 'content_review_qa_authorizations', field_name, 'SELECT')
           IS DISTINCT FROM (field_name IN ('id', 'user_id', 'course_id'))
        THEN RAISE EXCEPTION 'runtime QA metric projection column drift: %',field_name; END IF;
        IF has_column_privilege('os_agent_runtime', 'content_review_qa_authorizations', field_name, 'INSERT')
           OR has_column_privilege('os_agent_runtime', 'content_review_qa_authorizations', field_name, 'UPDATE')
        THEN RAISE EXCEPTION 'runtime can alter QA authorization column: %',field_name; END IF;
    END LOOP;
END
$qa_metric_projection_audit$;

SELECT json_build_object(
    'status', 'passed',
    'content_review_approval_boundary', 'passed',
    'runtime_can_read_content',
    has_table_privilege('os_agent_runtime', 'content_versions', 'SELECT'),
    'runtime_can_publish', false,
    'release_can_publish', false,
    'release_can_consume_once', false,
    'provision_can_read_responses', false,
    'privacy_can_read_responses', false,
    'backup_can_write', false,
    'maintenance_can_delete_only_operational_records', true,
    'release_transition_guard', 'enabled'
) AS privilege_evidence;
