\set ON_ERROR_STOP on

-- Prepared course-current transitions.  The login roles below intentionally
-- have no table DML; all mutation is performed by the narrow definer API.
DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles
                   WHERE rolname='os_agent_release_transition_owner') THEN
        CREATE ROLE os_agent_release_transition_owner NOLOGIN NOSUPERUSER
            NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles
                   WHERE rolname='os_agent_release_prepare') THEN
        CREATE ROLE os_agent_release_prepare LOGIN NOSUPERUSER
            NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
END
$roles$;
ALTER ROLE os_agent_release_transition_owner NOLOGIN NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_release_prepare LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA IF NOT EXISTS release_api AUTHORIZATION os_agent_release_transition_owner;
ALTER SCHEMA release_api OWNER TO os_agent_release_transition_owner;
REVOKE ALL ON SCHEMA release_api FROM PUBLIC, os_agent_release_prepare, os_agent_release;
GRANT USAGE ON SCHEMA release_api TO os_agent_release_prepare, os_agent_release;
REVOKE CREATE ON SCHEMA public FROM PUBLIC, os_agent_release_prepare, os_agent_release;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON ALL TABLES IN SCHEMA public
    FROM os_agent_release_prepare, os_agent_release;

-- Table-level REVOKE does not remove earlier column-level write grants.
DO $reset_release_columns$
DECLARE item record;
BEGIN
    FOR item IN
        SELECT c.relname,a.attname,r.rolname,x.privilege_type
        FROM pg_catalog.pg_attribute a
        JOIN pg_catalog.pg_class c ON c.oid=a.attrelid
        JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) x
        JOIN pg_catalog.pg_roles r ON r.oid=x.grantee
        WHERE n.nspname='public' AND a.attnum>0 AND NOT a.attisdropped
          AND r.rolname IN ('os_agent_release_prepare','os_agent_release')
          AND x.privilege_type IN ('INSERT','UPDATE','REFERENCES')
    LOOP
        EXECUTE pg_catalog.format('REVOKE %s (%I) ON public.%I FROM %I',
            item.privilege_type,item.attname,item.relname,item.rolname);
    END LOOP;
END
$reset_release_columns$;

-- The owner is the only principal with mutation rights used by the definer
-- functions.  Neither API login can issue table DML or call the other API.
GRANT USAGE ON SCHEMA public TO os_agent_release_transition_owner, os_agent_release_prepare;
GRANT SELECT ON public.content_versions TO os_agent_release_prepare;
-- PostgreSQL row-lock reads need UPDATE privilege on at least one column.
-- Only the NOLOGIN definer owner receives this, never a caller or API identity.
GRANT UPDATE (id) ON public.users, public.user_roles, public.roles
    TO os_agent_release_transition_owner;
GRANT USAGE ON SCHEMA content_api TO os_agent_release_transition_owner;
GRANT EXECUTE ON FUNCTION content_api.materialization_sha256(pg_catalog.text)
    TO os_agent_release_transition_owner;
GRANT EXECUTE ON FUNCTION content_api._canonical_float8(pg_catalog.float8),
    content_api._canonical_json(pg_catalog.json, pg_catalog.text, pg_catalog.float8),
    content_api._canonical_json_two_float8(pg_catalog.json, pg_catalog.text, pg_catalog.float8, pg_catalog.text, pg_catalog.float8)
    TO os_agent_release_transition_owner;
GRANT SELECT ON public.users, public.roles, public.user_roles, public.courses,
    public.content_versions, public.course_path_content_bindings,
    public.mastery_inheritance_recheck_assignments,
    public.content_assets, public.content_staging_rows, public.knowledge_points,
    public.knowledge_relations, public.layered_contents, public.teaching_content_blocks,
    public.questions, public.question_governance, public.question_knowledge_points,
    public.rubrics, public.learning_stages, public.learning_stage_knowledge_points,
    public.stage_blueprints, public.remediation_routes
    TO os_agent_release_transition_owner;
GRANT SELECT, INSERT, UPDATE ON public.release_prepared_authorizations
    TO os_agent_release_transition_owner;
GRANT SELECT, INSERT ON public.release_consumptions, public.audit_events
    TO os_agent_release_transition_owner;
GRANT UPDATE (status, published_by, published_at) ON public.content_versions
    TO os_agent_release_transition_owner;
GRANT UPDATE (current_content_version_id) ON public.courses
    TO os_agent_release_transition_owner;
GRANT INSERT, UPDATE (status, bound_at, bound_by_user_id)
    ON public.course_path_content_bindings TO os_agent_release_transition_owner;
GRANT UPDATE (status, cancelled_at, cancellation_reason_code)
    ON public.mastery_inheritance_recheck_assignments
    TO os_agent_release_transition_owner;

-- Both callers can read receipts; preparation also reads version metadata.
GRANT SELECT (id, operation, release_id, course_id, state, request_id,
    receipt_json, receipt_sha256, armed_binding_id, consumed_at, cancelled_at)
    ON public.release_prepared_authorizations
    TO os_agent_release_prepare, os_agent_release;
REVOKE INSERT, UPDATE, DELETE ON public.release_prepared_authorizations
    FROM os_agent_release_prepare, os_agent_release;
REVOKE INSERT, UPDATE, DELETE ON public.release_consumptions
    FROM os_agent_release_prepare, os_agent_release;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA release_api
    FROM PUBLIC, os_agent_release_prepare, os_agent_release;

CREATE OR REPLACE FUNCTION release_api._sha256(p_text text)
RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $$ SELECT encode(sha256(convert_to($1, 'UTF8')), 'hex') $$;
ALTER FUNCTION release_api._sha256(text) OWNER TO os_agent_release_transition_owner;
REVOKE ALL ON FUNCTION release_api._sha256(text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION release_api.prepare_course_current_transition(
    p_operation text, p_release_id text, p_course_id text,
    p_expected_pointer_version_id text, p_expected_active_binding_id text,
    p_expected_draft_binding_id text, p_source_content_version_id text,
    p_target_content_version_id text, p_workbook_sha256 text,
    p_assets_sha256 text, p_materialization_sha256 text,
    p_approval_sha256 text, p_authorization_sha256 text,
    p_target_receipt_sha256 text, p_expires_at timestamptz,
    p_paired_prepared_id text, p_request_id text
)
RETURNS TABLE(prepared_id text, state text, replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $prepare$
DECLARE
    v_context jsonb;
    v_publisher text;
    v_approved_by text;
    v_context_auth text;
    v_existing public.release_prepared_authorizations%ROWTYPE;
    v_course public.courses%ROWTYPE;
    v_active public.course_path_content_bindings%ROWTYPE;
    v_draft public.course_path_content_bindings%ROWTYPE;
    v_target public.content_versions%ROWTYPE;
    v_source public.content_versions%ROWTYPE;
    v_pair public.release_prepared_authorizations%ROWTYPE;
    v_id text;
    v_receipt text;
    v_path_type text;
    v_now timestamptz := clock_timestamp();
    v_role text := current_setting('role', true);
    v_action text := 'release.prepare.' || coalesce(p_operation, 'invalid');
BEGIN
    IF v_role <> 'os_agent_release_prepare' AND session_user <> 'os_agent_release_prepare' THEN
        RAISE EXCEPTION 'release_prepare_actor_denied';
    END IF;
    IF p_operation IS NULL OR p_operation NOT IN
       ('enter_course_current_review','publish_course_current',
        'disable_course_current','restore_course_current','rollback_course_current',
        'publish_exam_408','disable_exam_408')
       OR p_release_id IS NULL OR btrim(p_release_id) <> p_release_id
       OR p_release_id = '' OR p_course_id IS NULL
       OR p_request_id IS NULL OR length(p_request_id) NOT BETWEEN 1 AND 36
       OR btrim(p_request_id) <> p_request_id OR p_request_id = ''
       OR p_authorization_sha256 IS NULL
       OR p_authorization_sha256 !~ '^[0-9a-f]{64}$'
       OR p_workbook_sha256 IS NULL OR p_workbook_sha256 !~ '^[0-9a-f]{64}$'
       OR p_assets_sha256 IS NULL OR p_assets_sha256 !~ '^[0-9a-f]{64}$'
       OR p_materialization_sha256 IS NULL
       OR p_materialization_sha256 !~ '^[0-9a-f]{64}$'
       OR (p_approval_sha256 IS NOT NULL AND p_approval_sha256 !~ '^[0-9a-f]{64}$')
       OR (p_target_receipt_sha256 IS NOT NULL AND p_target_receipt_sha256 !~ '^[0-9a-f]{64}$')
       OR (p_expires_at IS NOT NULL AND p_expires_at <= v_now)
    THEN RAISE EXCEPTION 'release_prepare_invalid_request'; END IF;
    v_path_type := CASE WHEN p_operation IN ('publish_exam_408','disable_exam_408')
        THEN 'exam_408' ELSE 'course_current' END;

    BEGIN
        v_context := current_setting('release_api.prepare_context', true)::jsonb;
    EXCEPTION WHEN others THEN
        RAISE EXCEPTION 'release_prepare_context_required';
    END;
    v_publisher := nullif(btrim(v_context->>'publisher_user_id'), '');
    v_approved_by := nullif(btrim(v_context->>'approved_by'), '');
    v_context_auth := v_context->>'authorization_sha256';
    IF v_publisher IS NULL OR v_context_auth IS DISTINCT FROM p_authorization_sha256
       OR v_context->>'publisher_user_id' IS NULL
    THEN RAISE EXCEPTION 'release_prepare_context_required'; END IF;
    PERFORM set_config('release_api.prepare_context', '', true);

    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:release-request:' || p_request_id, 0));
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:learning-path-authority:' || p_course_id || ':' || v_path_type, 0));

    SELECT * INTO v_existing FROM public.release_prepared_authorizations
    WHERE request_id=p_request_id FOR UPDATE;
    IF FOUND THEN
        IF v_existing.operation IS DISTINCT FROM p_operation
           OR v_existing.release_id IS DISTINCT FROM p_release_id
           OR v_existing.course_id IS DISTINCT FROM p_course_id
           OR v_existing.expected_pointer_version_id IS DISTINCT FROM p_expected_pointer_version_id
           OR v_existing.expected_active_binding_id IS DISTINCT FROM p_expected_active_binding_id
           OR v_existing.expected_draft_binding_id IS DISTINCT FROM p_expected_draft_binding_id
           OR v_existing.source_content_version_id IS DISTINCT FROM p_source_content_version_id
           OR v_existing.target_content_version_id IS DISTINCT FROM p_target_content_version_id
           OR v_existing.workbook_sha256 IS DISTINCT FROM p_workbook_sha256
           OR v_existing.assets_sha256 IS DISTINCT FROM p_assets_sha256
           OR v_existing.materialization_sha256 IS DISTINCT FROM p_materialization_sha256
           OR v_existing.approval_sha256 IS DISTINCT FROM p_approval_sha256
           OR v_existing.authorization_sha256 IS DISTINCT FROM p_authorization_sha256
           OR v_existing.target_receipt_sha256 IS DISTINCT FROM p_target_receipt_sha256
           OR v_existing.expires_at IS DISTINCT FROM p_expires_at
           OR v_existing.paired_prepared_id IS DISTINCT FROM p_paired_prepared_id
           OR v_existing.publisher_user_id IS DISTINCT FROM v_publisher
           OR v_existing.approved_by IS DISTINCT FROM v_approved_by
        THEN RAISE EXCEPTION 'release_prepare_authorization_conflict'; END IF;
        RETURN QUERY SELECT v_existing.id::text, v_existing.state::text, true;
        RETURN;
    END IF;

    IF EXISTS (SELECT 1 FROM public.release_prepared_authorizations a
        WHERE a.release_id=p_release_id OR a.authorization_sha256=p_authorization_sha256)
    THEN RAISE EXCEPTION 'release_prepare_authorization_conflict'; END IF;
    SELECT * INTO v_course FROM public.courses WHERE id=p_course_id
        AND status='active' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'release_prepare_course_unavailable'; END IF;
    IF NOT EXISTS (SELECT 1 FROM public.users u
        JOIN public.user_roles ur ON ur.user_id=u.id
        JOIN public.roles r ON r.id=ur.role_id
        WHERE u.id=v_publisher AND u.status='active' AND u.deleted_at IS NULL
          AND r.code='admin' AND ur.scope_type='system' AND ur.scope_id IS NULL)
    THEN RAISE EXCEPTION 'release_prepare_actor_denied'; END IF;

    SELECT * INTO v_active FROM public.course_path_content_bindings
    WHERE id=p_expected_active_binding_id AND course_id=p_course_id
      AND path_type=v_path_type AND status='active' FOR UPDATE;
    IF p_expected_active_binding_id IS NOT NULL AND NOT FOUND
    THEN RAISE EXCEPTION 'release_prepare_binding_drift'; END IF;
    IF p_expected_active_binding_id IS NULL AND EXISTS
       (SELECT 1 FROM public.course_path_content_bindings
        WHERE course_id=p_course_id AND path_type=v_path_type AND status='active')
    THEN RAISE EXCEPTION 'release_prepare_binding_drift'; END IF;
    IF v_path_type='course_current' AND p_expected_active_binding_id IS NOT NULL
       AND v_course.current_content_version_id IS DISTINCT FROM v_active.content_version_id
    THEN RAISE EXCEPTION 'release_prepare_pointer_drift'; END IF;
    IF v_path_type='course_current' AND p_expected_active_binding_id IS NULL AND v_course.current_content_version_id IS NOT NULL
    THEN RAISE EXCEPTION 'release_prepare_pointer_drift'; END IF;
    IF v_path_type='course_current' AND p_expected_pointer_version_id IS DISTINCT FROM v_course.current_content_version_id
    THEN RAISE EXCEPTION 'release_prepare_pointer_drift'; END IF;
    IF v_path_type='exam_408' AND p_expected_pointer_version_id IS NOT NULL
    THEN RAISE EXCEPTION 'release_prepare_pointer_drift'; END IF;
    IF p_source_content_version_id IS DISTINCT FROM
       (CASE WHEN v_active.id IS NULL THEN NULL ELSE v_active.content_version_id END)
    THEN RAISE EXCEPTION 'release_prepare_binding_drift'; END IF;

    SELECT * INTO v_draft FROM public.course_path_content_bindings
    WHERE id=p_expected_draft_binding_id AND course_id=p_course_id
      AND path_type=v_path_type AND status='draft' FOR UPDATE;
    IF p_expected_draft_binding_id IS NOT NULL AND NOT FOUND
        THEN RAISE EXCEPTION 'release_prepare_binding_drift'; END IF;
    IF p_expected_draft_binding_id IS NULL AND EXISTS
       (SELECT 1 FROM public.course_path_content_bindings
        WHERE course_id=p_course_id AND path_type=v_path_type AND status='draft')
    THEN RAISE EXCEPTION 'release_prepare_binding_drift'; END IF;
    IF p_expected_draft_binding_id IS NOT NULL
       AND p_target_content_version_id IS DISTINCT FROM v_draft.content_version_id
    THEN RAISE EXCEPTION 'release_prepare_target_drift'; END IF;

    IF p_source_content_version_id IS NOT NULL THEN
        SELECT * INTO v_source FROM public.content_versions
        WHERE id=p_source_content_version_id FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION 'release_prepare_not_found'; END IF;
    END IF;
    IF p_target_content_version_id IS NOT NULL THEN
        SELECT * INTO v_target FROM public.content_versions
        WHERE id=p_target_content_version_id FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION 'release_prepare_not_found'; END IF;
        IF p_operation IN ('restore_course_current','rollback_course_current')
           AND v_target.status <> 'published'
        THEN RAISE EXCEPTION 'release_prepare_version_not_ready'; END IF;
        IF NOT v_target.teacher_approved AND p_approval_sha256 IS NOT NULL
        THEN RAISE EXCEPTION 'release_prepare_authorization_conflict'; END IF;
        IF v_target.workbook_sha256 IS DISTINCT FROM p_workbook_sha256
           OR v_target.assets_sha256 IS DISTINCT FROM p_assets_sha256
           OR v_target.materialization_sha256 IS DISTINCT FROM p_materialization_sha256
           OR v_target.status NOT IN ('staging','approved','published')
           OR v_target.validation_status IS DISTINCT FROM 'ready'
           OR v_target.validation_report #>> '{gates,source_integrity}' IS DISTINCT FROM 'passed'
           OR v_target.validation_report #>> '{gates,teacher_parameters}' IS DISTINCT FROM 'passed'
           OR (v_path_type='course_current'
               AND v_target.validation_report #>> '{content_origin,course_path}' = 'exam_408')
           OR (v_path_type='exam_408' AND (
               v_target.validation_report #>> '{content_origin,kind}' IS DISTINCT FROM 'original'
               OR v_target.validation_report #>> '{content_origin,course_path}' IS DISTINCT FROM 'exam_408'
               OR (v_target.validation_report #>> '{content_origin,scope}' IS DISTINCT FROM
                       'process_threads_pilot'
                   AND v_target.validation_report #>> '{content_origin,scope}' IS DISTINCT FROM
                       'full_operating_system_course')
               OR v_target.validation_report #>> '{content_origin,rights_status}' IS DISTINCT FROM 'owned'
               OR coalesce(v_target.validation_report::jsonb ? 'wangdao_408', false)))
           OR v_target.materialization_sha256 IS DISTINCT FROM
              content_api.materialization_sha256(v_target.id)
           OR EXISTS (SELECT 1 FROM public.learning_stages s
                      WHERE s.content_version_id=v_target.id
                        AND s.parameter_status NOT IN ('approved','excluded'))
           OR EXISTS (SELECT 1 FROM public.stage_blueprints s
                      WHERE s.content_version_id=v_target.id
                        AND s.parameter_status NOT IN ('approved','excluded'))
           OR EXISTS (SELECT 1 FROM public.remediation_routes r
                      WHERE r.content_version_id=v_target.id
                        AND r.rule_status NOT IN ('approved','excluded'))
        THEN RAISE EXCEPTION 'release_prepare_hash_mismatch'; END IF;
        IF v_target.teacher_approved AND (p_approval_sha256 IS NULL OR NOT EXISTS (
            SELECT 1 FROM public.audit_events AS a
            WHERE a.action='content.teacher_approved'
              AND a.resource_id=v_target.id AND a.details::jsonb->>'course_id'=p_course_id
              AND a.details::jsonb->>'approval_file_sha256'=p_approval_sha256))
        THEN RAISE EXCEPTION 'release_prepare_authorization_conflict'; END IF;
    ELSIF p_source_content_version_id IS NULL
       OR v_source.workbook_sha256 IS DISTINCT FROM p_workbook_sha256
       OR v_source.assets_sha256 IS DISTINCT FROM p_assets_sha256
       OR v_source.materialization_sha256 IS DISTINCT FROM p_materialization_sha256
    THEN RAISE EXCEPTION 'release_prepare_hash_mismatch'; END IF;

    IF p_operation IN ('disable_course_current','disable_exam_408') THEN
        IF p_target_content_version_id IS NULL OR p_paired_prepared_id IS NOT NULL
        THEN RAISE EXCEPTION 'release_prepare_target_drift'; END IF;
    ELSIF p_operation='enter_course_current_review' THEN
        IF p_target_content_version_id IS NULL OR p_expected_draft_binding_id IS NULL
           OR p_target_content_version_id IS DISTINCT FROM v_draft.content_version_id
           OR p_paired_prepared_id IS NULL
        THEN RAISE EXCEPTION 'release_prepare_target_drift'; END IF;
        SELECT * INTO v_pair FROM public.release_prepared_authorizations
        WHERE id=p_paired_prepared_id FOR UPDATE;
        IF NOT FOUND OR v_pair.operation <> (CASE WHEN v_path_type='exam_408'
                THEN 'disable_exam_408' ELSE 'disable_course_current' END)
           OR v_pair.state <> 'prepared' OR v_pair.course_id <> p_course_id
           OR v_pair.paired_prepared_id IS NOT NULL
           OR v_pair.target_content_version_id IS DISTINCT FROM p_target_content_version_id
           OR v_pair.source_content_version_id IS DISTINCT FROM p_source_content_version_id
           OR v_pair.expected_pointer_version_id IS DISTINCT FROM p_expected_pointer_version_id
           OR v_pair.expected_active_binding_id IS DISTINCT FROM p_expected_active_binding_id
           OR v_pair.expected_draft_binding_id IS DISTINCT FROM p_expected_draft_binding_id
           OR v_pair.workbook_sha256 IS DISTINCT FROM p_workbook_sha256
           OR v_pair.assets_sha256 IS DISTINCT FROM p_assets_sha256
           OR v_pair.materialization_sha256 IS DISTINCT FROM p_materialization_sha256
        THEN RAISE EXCEPTION 'release_prepare_pair_invalid'; END IF;
    ELSE
        IF p_target_content_version_id IS NULL
           OR p_target_content_version_id = p_source_content_version_id
           OR p_paired_prepared_id IS NULL
        THEN RAISE EXCEPTION 'release_prepare_target_drift'; END IF;
        SELECT * INTO v_pair FROM public.release_prepared_authorizations
        WHERE id=p_paired_prepared_id FOR UPDATE;
        IF NOT FOUND OR v_pair.operation <> (CASE WHEN v_path_type='exam_408'
                THEN 'disable_exam_408' ELSE 'disable_course_current' END)
           OR v_pair.state <> 'prepared' OR v_pair.course_id <> p_course_id
           OR v_pair.paired_prepared_id IS NOT NULL
           OR v_pair.target_content_version_id IS DISTINCT FROM p_target_content_version_id
           OR v_pair.source_content_version_id IS DISTINCT FROM p_source_content_version_id
           OR v_pair.expected_pointer_version_id IS DISTINCT FROM p_expected_pointer_version_id
           OR v_pair.expected_active_binding_id IS DISTINCT FROM p_expected_active_binding_id
           OR v_pair.expected_draft_binding_id IS DISTINCT FROM p_expected_draft_binding_id
           OR v_pair.workbook_sha256 IS DISTINCT FROM p_workbook_sha256
           OR v_pair.assets_sha256 IS DISTINCT FROM p_assets_sha256
           OR v_pair.materialization_sha256 IS DISTINCT FROM p_materialization_sha256
           OR EXISTS (SELECT 1 FROM public.release_prepared_authorizations x
                      WHERE x.paired_prepared_id=p_paired_prepared_id AND x.id<>p_paired_prepared_id)
        THEN RAISE EXCEPTION 'release_prepare_pair_invalid'; END IF;
        IF p_expected_draft_binding_id IS NOT NULL
           AND p_target_content_version_id IS DISTINCT FROM v_draft.content_version_id
        THEN RAISE EXCEPTION 'release_prepare_target_drift'; END IF;
    END IF;

    v_id := pg_catalog.gen_random_uuid()::text;
    v_receipt := pg_catalog.jsonb_build_object(
        'prepared_id',v_id,'operation',p_operation,'release_id',p_release_id,
        'course_id',p_course_id,'expected_pointer_version_id',p_expected_pointer_version_id,
        'expected_active_binding_id',p_expected_active_binding_id,
        'expected_draft_binding_id',p_expected_draft_binding_id,
        'source_content_version_id',p_source_content_version_id,
        'target_content_version_id',p_target_content_version_id,
        'workbook_sha256',p_workbook_sha256,'assets_sha256',p_assets_sha256,
        'materialization_sha256',p_materialization_sha256,'approval_sha256',p_approval_sha256,
        'authorization_sha256',p_authorization_sha256,'target_receipt_sha256',p_target_receipt_sha256,
        'expires_at',p_expires_at,'paired_prepared_id',p_paired_prepared_id,
        'request_id',p_request_id,'publisher_user_id',v_publisher,'approved_by',v_approved_by
    )::text;
    INSERT INTO public.release_prepared_authorizations
      (id,operation,release_id,course_id,expected_pointer_version_id,
       expected_active_binding_id,expected_draft_binding_id,source_content_version_id,
       target_content_version_id,workbook_sha256,assets_sha256,materialization_sha256,
       approval_sha256,authorization_sha256,target_receipt_sha256,expires_at,
       paired_prepared_id,request_id,state,publisher_user_id,approved_by,receipt_json,
       receipt_sha256,created_at)
    VALUES
      (v_id,p_operation,p_release_id,p_course_id,p_expected_pointer_version_id,
       p_expected_active_binding_id,p_expected_draft_binding_id,p_source_content_version_id,
       p_target_content_version_id,p_workbook_sha256,p_assets_sha256,p_materialization_sha256,
       p_approval_sha256,p_authorization_sha256,p_target_receipt_sha256,p_expires_at,
       p_paired_prepared_id,p_request_id,'prepared',v_publisher,v_approved_by,v_receipt,
       release_api._sha256(v_receipt),v_now);
    INSERT INTO public.audit_events
      (id,actor_user_id,action,outcome,resource_type,resource_id,request_id,details,created_at)
    VALUES (pg_catalog.gen_random_uuid()::text,v_publisher,v_action,'succeeded',
      'release_prepared_authorization',v_id,p_request_id,
      pg_catalog.jsonb_build_object('course_id',p_course_id,'operation',p_operation,
        'receipt_sha256',release_api._sha256(v_receipt)),v_now);
    RETURN QUERY SELECT v_id, 'prepared'::text, false;
END
$prepare$;
ALTER FUNCTION release_api.prepare_course_current_transition(text,text,text,text,text,text,text,text,text,text,text,text,text,text,timestamptz,text,text)
    OWNER TO os_agent_release_transition_owner;
REVOKE ALL ON FUNCTION release_api.prepare_course_current_transition(text,text,text,text,text,text,text,text,text,text,text,text,text,text,timestamptz,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_api.prepare_course_current_transition(text,text,text,text,text,text,text,text,text,text,text,text,text,text,timestamptz,text,text) TO os_agent_release_prepare;

CREATE OR REPLACE FUNCTION release_api.execute_course_current_transition(
    p_prepared_id text, p_prepared_receipt_sha256 text, p_request_id text
)
RETURNS TABLE(operation text, course_id text, binding_id text,
              content_version_id text, state text, consumed_at timestamptz,
              replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $execute$
DECLARE
    v_a public.release_prepared_authorizations%ROWTYPE;
    v_pair public.release_prepared_authorizations%ROWTYPE;
    v_course public.courses%ROWTYPE;
    v_active public.course_path_content_bindings%ROWTYPE;
    v_draft public.course_path_content_bindings%ROWTYPE;
    v_target public.content_versions%ROWTYPE;
    v_binding text;
    v_version text;
    v_path_type text;
    v_now timestamptz := clock_timestamp();
    v_role text := current_setting('role', true);
    v_replay boolean := false;
BEGIN
    IF v_role <> 'os_agent_release' AND session_user <> 'os_agent_release'
    THEN RAISE EXCEPTION 'release_execute_actor_denied'; END IF;
    IF p_prepared_id IS NULL OR p_prepared_receipt_sha256 IS NULL
       OR p_prepared_receipt_sha256 !~ '^[0-9a-f]{64}$'
       OR p_request_id IS NULL OR length(p_request_id) NOT BETWEEN 1 AND 36
       OR btrim(p_request_id) <> p_request_id
    THEN RAISE EXCEPTION 'release_execute_invalid_request'; END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:release-execute-request:' || p_request_id, 0));
    SELECT a.* INTO v_a FROM public.release_prepared_authorizations AS a
    WHERE a.id=p_prepared_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'release_execute_not_found'; END IF;
    v_path_type := CASE WHEN v_a.operation IN ('publish_exam_408','disable_exam_408')
        THEN 'exam_408' ELSE 'course_current' END;
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:learning-path-authority:' || v_a.course_id || ':' || v_path_type, 0));
    SELECT c.* INTO v_course FROM public.courses AS c WHERE c.id=v_a.course_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'release_execute_course_unavailable'; END IF;
    SELECT a.* INTO v_a FROM public.release_prepared_authorizations AS a
    WHERE a.id=p_prepared_id FOR UPDATE;
    v_now := clock_timestamp();
    IF NOT FOUND THEN RAISE EXCEPTION 'release_execute_not_found'; END IF;
    IF v_a.receipt_sha256 IS DISTINCT FROM p_prepared_receipt_sha256
    THEN RAISE EXCEPTION 'release_execute_receipt_mismatch'; END IF;
    IF v_a.state='consumed' THEN
        IF v_a.execute_request_id IS DISTINCT FROM p_request_id
        THEN RAISE EXCEPTION 'release_execute_state_conflict'; END IF;
        v_replay := true;
        RETURN QUERY SELECT v_a.operation::text,v_a.course_id::text,v_a.armed_binding_id::text,
            coalesce(v_a.target_content_version_id,v_a.source_content_version_id)::text,
            v_a.state::text,v_a.consumed_at,v_replay;
        RETURN;
    END IF;
    IF v_a.state='cancelled' THEN RAISE EXCEPTION 'release_execute_state_conflict'; END IF;
    IF v_a.state <> 'armed' AND v_course.status <> 'active'
    THEN RAISE EXCEPTION 'release_execute_course_unavailable'; END IF;
    IF v_a.state <> 'armed' THEN
        PERFORM 1 FROM public.users AS u
        JOIN public.user_roles AS ur ON ur.user_id=u.id
        JOIN public.roles AS r ON r.id=ur.role_id
        WHERE u.id=v_a.publisher_user_id AND u.status='active' AND u.deleted_at IS NULL
          AND r.code='admin' AND ur.scope_type='system' AND ur.scope_id IS NULL
        FOR SHARE OF u, ur, r;
        IF NOT FOUND THEN RAISE EXCEPTION 'release_execute_actor_denied'; END IF;
    END IF;

    -- An armed disable is a deliberately narrow emergency follow-up.  Its
    -- original expiry and content readiness are no longer rechecked.
    IF v_a.operation IN ('disable_course_current','disable_exam_408') AND v_a.state='armed' THEN
        SELECT b.* INTO v_active FROM public.course_path_content_bindings AS b
        WHERE b.id=v_a.armed_binding_id AND b.course_id=v_a.course_id
          AND b.path_type=v_path_type AND b.status IN ('active','draft') FOR UPDATE;
        IF NOT FOUND OR (v_path_type='course_current' AND v_active.status='active'
            AND v_course.current_content_version_id IS DISTINCT FROM v_active.content_version_id)
           OR (v_path_type='course_current' AND v_active.status='draft'
               AND v_course.current_content_version_id IS NOT NULL)
        THEN RAISE EXCEPTION 'release_execute_armed_binding_mismatch'; END IF;
        IF v_path_type='course_current' THEN
            UPDATE public.courses SET current_content_version_id=NULL WHERE id=v_a.course_id;
        END IF;
        UPDATE public.course_path_content_bindings SET status='retired'
        WHERE id=v_a.armed_binding_id;
        IF v_path_type='course_current' THEN
            UPDATE public.course_path_content_bindings SET status='retired'
            WHERE course_path_content_bindings.course_id=v_a.course_id
              AND course_path_content_bindings.path_type='course_current'
              AND course_path_content_bindings.status='draft';
        END IF;
        v_binding := v_a.armed_binding_id;
        v_version := v_active.content_version_id;
    ELSE
        IF v_a.state <> 'prepared' THEN RAISE EXCEPTION 'release_execute_state_conflict'; END IF;
        IF v_a.operation IN ('disable_course_current','disable_exam_408')
        THEN RAISE EXCEPTION 'release_execute_state_conflict'; END IF;
        IF v_a.expires_at IS NOT NULL AND v_a.expires_at <= v_now
        THEN RAISE EXCEPTION 'release_execute_expired'; END IF;
        IF v_path_type='course_current'
           AND v_course.current_content_version_id IS DISTINCT FROM v_a.expected_pointer_version_id
        THEN RAISE EXCEPTION 'release_execute_pointer_drift'; END IF;
        IF v_path_type='exam_408' AND v_a.expected_pointer_version_id IS NOT NULL
        THEN RAISE EXCEPTION 'release_execute_pointer_drift'; END IF;
        SELECT b.* INTO v_active FROM public.course_path_content_bindings AS b
        WHERE b.id=v_a.expected_active_binding_id AND b.course_id=v_a.course_id
          AND b.path_type=v_path_type AND b.status='active' FOR UPDATE;
        IF v_a.expected_active_binding_id IS NOT NULL AND NOT FOUND
        THEN RAISE EXCEPTION 'release_execute_binding_drift'; END IF;
        IF v_a.expected_active_binding_id IS NULL AND EXISTS
           (SELECT 1 FROM public.course_path_content_bindings AS b
            WHERE b.course_id=v_a.course_id AND b.path_type=v_path_type AND b.status='active')
        THEN RAISE EXCEPTION 'release_execute_binding_drift'; END IF;
        IF v_a.source_content_version_id IS DISTINCT FROM
           (CASE WHEN v_active.id IS NULL THEN NULL ELSE v_active.content_version_id END)
        THEN RAISE EXCEPTION 'release_execute_binding_drift'; END IF;
        IF v_a.operation IN ('publish_course_current','restore_course_current',
                             'rollback_course_current','publish_exam_408') THEN
            SELECT cv.* INTO v_target FROM public.content_versions AS cv
            WHERE cv.id=v_a.target_content_version_id FOR UPDATE;
            IF v_a.operation IN ('restore_course_current','rollback_course_current')
               AND v_target.status <> 'published'
            THEN RAISE EXCEPTION 'release_execute_version_not_ready'; END IF;
            IF NOT v_target.teacher_approved AND v_a.approval_sha256 IS NOT NULL
            THEN RAISE EXCEPTION 'release_execute_authorization_conflict'; END IF;
            IF NOT FOUND OR v_target.workbook_sha256 IS DISTINCT FROM v_a.workbook_sha256
               OR v_target.assets_sha256 IS DISTINCT FROM v_a.assets_sha256
               OR v_target.materialization_sha256 IS DISTINCT FROM v_a.materialization_sha256
               OR v_target.status NOT IN ('staging','approved','published')
               OR v_target.validation_status IS DISTINCT FROM 'ready'
               OR v_target.validation_report #>> '{gates,source_integrity}' IS DISTINCT FROM 'passed'
               OR v_target.validation_report #>> '{gates,teacher_parameters}' IS DISTINCT FROM 'passed'
               OR (v_path_type='exam_408' AND (
                   v_target.validation_report #>> '{content_origin,kind}' IS DISTINCT FROM 'original'
                   OR v_target.validation_report #>> '{content_origin,course_path}' IS DISTINCT FROM 'exam_408'
                   OR (v_target.validation_report #>> '{content_origin,scope}' IS DISTINCT FROM
                           'process_threads_pilot'
                       AND v_target.validation_report #>> '{content_origin,scope}' IS DISTINCT FROM
                           'full_operating_system_course')
                   OR v_target.validation_report #>> '{content_origin,rights_status}' IS DISTINCT FROM 'owned'
                   OR coalesce(v_target.validation_report::jsonb ? 'wangdao_408', false)))
               OR v_target.materialization_sha256 IS DISTINCT FROM content_api.materialization_sha256(v_target.id)
               OR EXISTS (SELECT 1 FROM public.learning_stages s WHERE s.content_version_id=v_target.id
                          AND s.parameter_status NOT IN ('approved','excluded'))
               OR EXISTS (SELECT 1 FROM public.stage_blueprints s WHERE s.content_version_id=v_target.id
                          AND s.parameter_status NOT IN ('approved','excluded'))
               OR EXISTS (SELECT 1 FROM public.remediation_routes r WHERE r.content_version_id=v_target.id
                          AND r.rule_status NOT IN ('approved','excluded'))
            THEN RAISE EXCEPTION 'release_execute_hash_mismatch'; END IF;
            IF v_target.teacher_approved AND (v_a.approval_sha256 IS NULL OR NOT EXISTS (
                SELECT 1 FROM public.audit_events AS a
                WHERE a.action='content.teacher_approved'
                  AND a.resource_id=v_target.id AND a.details::jsonb->>'course_id'=v_a.course_id
                  AND a.details::jsonb->>'approval_file_sha256'=v_a.approval_sha256))
            THEN RAISE EXCEPTION 'release_execute_authorization_conflict'; END IF;
            SELECT b.* INTO v_draft FROM public.course_path_content_bindings AS b
            WHERE b.id=v_a.expected_draft_binding_id AND b.course_id=v_a.course_id
              AND b.path_type=v_path_type AND b.status='draft' FOR UPDATE;
            IF v_a.expected_draft_binding_id IS NOT NULL AND NOT FOUND
            THEN RAISE EXCEPTION 'release_execute_binding_drift'; END IF;
            IF v_a.expected_draft_binding_id IS NULL AND EXISTS (
                SELECT 1 FROM public.course_path_content_bindings b
                WHERE b.course_id=v_a.course_id AND b.path_type=v_path_type AND b.status='draft')
            THEN RAISE EXCEPTION 'release_execute_binding_drift'; END IF;
            IF v_a.expected_draft_binding_id IS NOT NULL
               AND v_draft.content_version_id IS DISTINCT FROM v_a.target_content_version_id
            THEN RAISE EXCEPTION 'release_execute_target_drift'; END IF;
            IF v_active.id IS NOT NULL AND v_active.id IS DISTINCT FROM v_draft.id THEN
                UPDATE public.course_path_content_bindings SET status='retired'
                WHERE id=v_active.id;
            END IF;
            IF v_draft.id IS NOT NULL THEN
                v_binding := v_draft.id;
                UPDATE public.course_path_content_bindings SET status='active', bound_at=v_now,
                    bound_by_user_id=v_a.publisher_user_id WHERE id=v_draft.id;
            ELSE
                v_binding := pg_catalog.gen_random_uuid()::text;
                INSERT INTO public.course_path_content_bindings
                    (id,course_id,path_type,content_version_id,status,bound_at,bound_by_user_id)
                VALUES (v_binding,v_a.course_id,v_path_type,v_a.target_content_version_id,
                    'active',v_now,v_a.publisher_user_id);
            END IF;
            IF v_active.id IS NOT NULL AND v_active.id <> v_binding
               AND EXISTS (SELECT 1 FROM public.course_path_content_bindings
                           WHERE id=v_active.id AND status='active') THEN
                UPDATE public.course_path_content_bindings SET status='retired'
                WHERE id=v_active.id;
            END IF;
            IF v_target.status <> 'published' THEN
                UPDATE public.content_versions SET status='published',
                    published_by=v_a.publisher_user_id,published_at=v_now
                WHERE content_versions.id=v_a.target_content_version_id
                  AND content_versions.status IN ('staging','approved');
                IF NOT FOUND THEN RAISE EXCEPTION 'release_execute_target_drift'; END IF;
            END IF;
            IF v_path_type='course_current' THEN
                UPDATE public.courses SET current_content_version_id=v_a.target_content_version_id
                WHERE id=v_a.course_id;
            END IF;
            v_version := v_a.target_content_version_id;
            IF v_a.paired_prepared_id IS NOT NULL THEN
                SELECT * INTO v_pair FROM public.release_prepared_authorizations
                WHERE id=v_a.paired_prepared_id FOR UPDATE;
                IF NOT FOUND OR v_pair.operation <> (CASE WHEN v_path_type='exam_408'
                        THEN 'disable_exam_408' ELSE 'disable_course_current' END)
                   OR v_pair.state <> 'prepared' THEN RAISE EXCEPTION 'release_execute_pair_invalid'; END IF;
                UPDATE public.release_prepared_authorizations SET state='armed',
                    armed_binding_id=v_binding,armed_at=v_now WHERE id=v_pair.id;
            END IF;
        ELSIF v_a.operation='enter_course_current_review' THEN
            SELECT cv.* INTO v_target FROM public.content_versions AS cv
            WHERE cv.id=v_a.target_content_version_id FOR UPDATE;
            IF NOT v_target.teacher_approved AND v_a.approval_sha256 IS NOT NULL
            THEN RAISE EXCEPTION 'release_execute_authorization_conflict'; END IF;
            IF NOT FOUND OR v_target.workbook_sha256 IS DISTINCT FROM v_a.workbook_sha256
               OR v_target.assets_sha256 IS DISTINCT FROM v_a.assets_sha256
               OR v_target.materialization_sha256 IS DISTINCT FROM v_a.materialization_sha256
               OR v_target.status NOT IN ('staging','approved','published')
               OR v_target.validation_status IS DISTINCT FROM 'ready'
               OR v_target.validation_report #>> '{gates,source_integrity}' IS DISTINCT FROM 'passed'
               OR v_target.validation_report #>> '{gates,teacher_parameters}' IS DISTINCT FROM 'passed'
               OR v_target.materialization_sha256 IS DISTINCT FROM content_api.materialization_sha256(v_target.id)
               OR EXISTS (SELECT 1 FROM public.learning_stages s WHERE s.content_version_id=v_target.id
                          AND s.parameter_status NOT IN ('approved','excluded'))
               OR EXISTS (SELECT 1 FROM public.stage_blueprints s WHERE s.content_version_id=v_target.id
                          AND s.parameter_status NOT IN ('approved','excluded'))
               OR EXISTS (SELECT 1 FROM public.remediation_routes r WHERE r.content_version_id=v_target.id
                          AND r.rule_status NOT IN ('approved','excluded'))
            THEN RAISE EXCEPTION 'release_execute_hash_mismatch'; END IF;
            IF v_target.teacher_approved AND (v_a.approval_sha256 IS NULL OR NOT EXISTS (
                SELECT 1 FROM public.audit_events AS a
                WHERE a.action='content.teacher_approved'
                  AND a.resource_id=v_target.id AND a.details::jsonb->>'course_id'=v_a.course_id
                  AND a.details::jsonb->>'approval_file_sha256'=v_a.approval_sha256))
            THEN RAISE EXCEPTION 'release_execute_authorization_conflict'; END IF;
            SELECT b.* INTO v_draft FROM public.course_path_content_bindings AS b
            WHERE b.id=v_a.expected_draft_binding_id AND b.course_id=v_a.course_id
              AND b.path_type='course_current' AND b.status='draft' FOR UPDATE;
            IF NOT FOUND OR v_draft.content_version_id IS DISTINCT FROM v_a.target_content_version_id
            THEN RAISE EXCEPTION 'release_execute_binding_drift'; END IF;
            IF v_active.id IS NOT NULL THEN
                UPDATE public.course_path_content_bindings SET status='retired' WHERE id=v_active.id;
            END IF;
            UPDATE public.courses SET current_content_version_id=NULL WHERE id=v_a.course_id;
            v_binding := v_draft.id; v_version := v_draft.content_version_id;
            SELECT * INTO v_pair FROM public.release_prepared_authorizations
            WHERE id=v_a.paired_prepared_id FOR UPDATE;
            IF NOT FOUND OR v_pair.operation <> 'disable_course_current'
               OR v_pair.state <> 'prepared' THEN RAISE EXCEPTION 'release_execute_pair_invalid'; END IF;
            UPDATE public.release_prepared_authorizations SET state='armed',
                armed_binding_id=v_binding,armed_at=v_now WHERE id=v_pair.id;
        END IF;
    END IF;

    -- A pointer change makes old unfinished version rechecks inapplicable.
    IF v_path_type='course_current' THEN
        UPDATE public.mastery_inheritance_recheck_assignments
        SET status='cancelled',cancelled_at=v_now,cancellation_reason_code='course_current_changed'
        WHERE mastery_inheritance_recheck_assignments.course_id=v_a.course_id
          AND mastery_inheritance_recheck_assignments.status='assigned';
    END IF;
    INSERT INTO public.release_consumptions
      (id,release_id,authorization_file_sha256,content_version_id,approved_by,publisher_id,
       consumed_at,prepared_authorization_id)
    VALUES (pg_catalog.gen_random_uuid()::text,v_a.release_id,v_a.authorization_sha256,
      v_version,v_a.approved_by,v_a.publisher_user_id,v_now,v_a.id);
    UPDATE public.release_prepared_authorizations SET state='consumed',
        execute_request_id=p_request_id,armed_binding_id=v_binding,consumed_at=v_now
    WHERE id=v_a.id;
    INSERT INTO public.audit_events
      (id,actor_user_id,action,outcome,resource_type,resource_id,request_id,details,created_at)
    VALUES (pg_catalog.gen_random_uuid()::text,v_a.publisher_user_id,
      'release.execute.'||v_a.operation,'succeeded','release_prepared_authorization',v_a.id,
      p_request_id,pg_catalog.jsonb_build_object('course_id',v_a.course_id,
      'binding_id',v_binding,'content_version_id',v_version,'receipt_sha256',v_a.receipt_sha256),v_now);
    RETURN QUERY SELECT v_a.operation::text,v_a.course_id::text,v_binding::text,v_version::text,'consumed'::text,v_now,false;
END
$execute$;
ALTER FUNCTION release_api.execute_course_current_transition(text,text,text)
    OWNER TO os_agent_release_transition_owner;
REVOKE ALL ON FUNCTION release_api.execute_course_current_transition(text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_api.execute_course_current_transition(text,text,text)
    TO os_agent_release;

CREATE OR REPLACE FUNCTION release_api.cancel_course_current_transition(
    p_prepared_id text, p_request_id text
)
RETURNS TABLE(prepared_id text, state text, replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $cancel$
DECLARE
    v_a public.release_prepared_authorizations%ROWTYPE;
BEGIN
    IF current_setting('role', true) <> 'os_agent_release_prepare'
       AND session_user <> 'os_agent_release_prepare'
    THEN RAISE EXCEPTION 'release_cancel_actor_denied'; END IF;
    IF p_prepared_id IS NULL OR p_request_id IS NULL OR length(p_request_id) NOT BETWEEN 1 AND 36
       OR btrim(p_request_id) <> p_request_id OR p_request_id=''
    THEN RAISE EXCEPTION 'release_cancel_invalid_request'; END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:release-request:' || p_request_id, 0));
    SELECT * INTO v_a FROM public.release_prepared_authorizations
    WHERE id=p_prepared_id FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'release_cancel_not_found'; END IF;
    IF EXISTS (SELECT 1 FROM public.release_prepared_authorizations a
        WHERE a.cancel_request_id=p_request_id AND a.id<>p_prepared_id)
    THEN RAISE EXCEPTION 'release_cancel_request_conflict'; END IF;
    IF v_a.state='cancelled' THEN
        IF v_a.cancel_request_id IS DISTINCT FROM p_request_id
        THEN RAISE EXCEPTION 'release_cancel_request_conflict'; END IF;
        RETURN QUERY SELECT v_a.id::text,v_a.state::text,true; RETURN;
    END IF;
    IF v_a.state <> 'prepared' THEN RAISE EXCEPTION 'release_cancel_state_conflict'; END IF;
    UPDATE public.release_prepared_authorizations SET state='cancelled',cancelled_at=clock_timestamp(),
        cancel_request_id=p_request_id
    WHERE id=p_prepared_id;
    INSERT INTO public.audit_events
      (id,actor_user_id,action,outcome,resource_type,resource_id,request_id,details,created_at)
    VALUES (pg_catalog.gen_random_uuid()::text,v_a.publisher_user_id,'release.cancel.prepared',
      'succeeded','release_prepared_authorization',v_a.id,p_request_id,
      pg_catalog.json_build_object('course_id',v_a.course_id),pg_catalog.clock_timestamp());
    RETURN QUERY SELECT p_prepared_id,'cancelled'::text,false;
END
$cancel$;
ALTER FUNCTION release_api.cancel_course_current_transition(text,text)
    OWNER TO os_agent_release_transition_owner;
REVOKE ALL ON FUNCTION release_api.cancel_course_current_transition(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_api.cancel_course_current_transition(text,text)
    TO os_agent_release_prepare;

-- Keep the existing release guard, but permit only the transition owner to
-- write course-current publication status.  The ordinary release role remains
-- read-only and the existing exam_408 guard remains unchanged.
CREATE OR REPLACE FUNCTION public.os_agent_guard_release_transition()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,public
AS $guard$
BEGIN
    IF NEW.status='published' AND OLD.status IS DISTINCT FROM 'published'
       AND current_user NOT IN ('os_agent_release','os_agent_release_transition_owner')
    THEN RAISE EXCEPTION 'published transition requires os_agent_release'; END IF;
    IF OLD.status='published' AND NEW.status IS DISTINCT FROM 'published'
       AND current_user NOT IN ('os_agent_release','os_agent_release_transition_owner')
    THEN RAISE EXCEPTION 'published rollback requires os_agent_release'; END IF;
    RETURN NEW;
END
$guard$;
REVOKE ALL ON FUNCTION public.os_agent_guard_release_transition() FROM PUBLIC;
