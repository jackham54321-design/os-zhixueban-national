-- Install with content-materialization.sql in a controlled transaction after schema migration.
-- Approval is not publication; this file never changes the current course pointer.
DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='os_agent_content_review_owner') THEN
        CREATE ROLE os_agent_content_review_owner NOLOGIN NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='os_agent_content_review') THEN
        CREATE ROLE os_agent_content_review LOGIN NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
END
$roles$;

ALTER ROLE os_agent_content_review_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_content_review LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
-- Installation only: catalog-derived names, never caller input or function-time SQL.
DO $reset_memberships$
DECLARE v_member record;
BEGIN
    FOR v_member IN
        SELECT granted.rolname AS granted_role, member.rolname AS member_role
        FROM pg_catalog.pg_auth_members AS membership
        JOIN pg_catalog.pg_roles AS granted ON granted.oid=membership.roleid
        JOIN pg_catalog.pg_roles AS member ON member.oid=membership.member
        WHERE granted.rolname IN ('os_agent_content_review_owner','os_agent_content_review')
           OR member.rolname IN ('os_agent_content_review_owner','os_agent_content_review')
    LOOP
        EXECUTE pg_catalog.format('REVOKE %I FROM %I', v_member.granted_role, v_member.member_role);
    END LOOP;
END
$reset_memberships$;

CREATE SCHEMA IF NOT EXISTS content_api AUTHORIZATION os_agent_content_review_owner;
ALTER SCHEMA content_api OWNER TO os_agent_content_review_owner;
REVOKE ALL ON SCHEMA content_api FROM PUBLIC;
REVOKE ALL ON SCHEMA content_api, public FROM os_agent_content_review;
REVOKE ALL ON ALL TABLES IN SCHEMA public
    FROM os_agent_content_review, os_agent_content_review_owner;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public
    FROM os_agent_content_review, os_agent_content_review_owner;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA content_api FROM PUBLIC, os_agent_content_review;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM os_agent_content_review;
-- Table-level REVOKE does not remove old column-level grants.
DO $reset_columns$
DECLARE v_table record;
BEGIN
    FOR v_table IN
        SELECT c.relname, pg_catalog.string_agg(pg_catalog.quote_ident(a.attname), ',') AS columns
        FROM pg_catalog.pg_class AS c
        JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
        JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.oid
        WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
          AND a.attnum>0 AND NOT a.attisdropped
        GROUP BY c.relname
    LOOP
        EXECUTE pg_catalog.format('REVOKE ALL (%s) ON public.%I FROM os_agent_content_review, os_agent_content_review_owner',
            v_table.columns, v_table.relname);
    END LOOP;
    IF pg_catalog.has_schema_privilege('os_agent_content_review','public','CREATE')
       OR EXISTS (SELECT 1 FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_roles AS r ON r.oid=c.relowner
           WHERE r.rolname IN ('os_agent_content_review','os_agent_content_review_owner'))
       OR EXISTS (SELECT 1 FROM pg_catalog.pg_proc AS p JOIN pg_catalog.pg_roles AS r ON r.oid=p.proowner
           WHERE r.rolname='os_agent_content_review'
              OR (r.rolname='os_agent_content_review_owner'
                  AND p.oid IS DISTINCT FROM pg_catalog.to_regprocedure(
                      'content_api.bind_course_current_review(text,text,text,text)')
                  AND p.oid IS DISTINCT FROM pg_catalog.to_regprocedure(
                      'content_api.bind_exam_408_review(text,text,text,text)')
                  AND p.oid IS DISTINCT FROM pg_catalog.to_regprocedure(
                      'content_api.bind_review_internal(text,text,text,text,text)')))
    THEN RAISE EXCEPTION 'content review role owns objects or inherits public CREATE; operator repair required'; END IF;
END
$reset_columns$;
GRANT USAGE ON SCHEMA public, content_api TO os_agent_content_review_owner;
GRANT USAGE ON SCHEMA content_api TO os_agent_content_review;
GRANT USAGE ON SCHEMA public TO os_agent_content_review;
-- Read-only materialization recomputation by the CLI, never raw mutation.
GRANT SELECT ON public.content_versions, public.content_assets,
    public.content_staging_rows, public.knowledge_points, public.knowledge_relations,
    public.layered_contents, public.teaching_content_blocks, public.questions,
    public.question_governance, public.rubrics, public.learning_stages,
    public.learning_stage_knowledge_points, public.stage_blueprints,
    public.remediation_routes, public.question_knowledge_points TO os_agent_content_review;

GRANT SELECT ON public.users, public.roles, public.user_roles, public.courses,
    public.content_versions, public.course_path_content_bindings, public.audit_events
TO os_agent_content_review_owner;
GRANT INSERT ON public.course_path_content_bindings, public.audit_events
TO os_agent_content_review_owner;
GRANT UPDATE (status) ON public.course_path_content_bindings TO os_agent_content_review_owner;
-- SELECT FOR SHARE / UPDATE requires a column-level UPDATE privilege.
GRANT UPDATE (id) ON public.users, public.user_roles, public.courses,
    public.content_versions TO os_agent_content_review_owner;

CREATE OR REPLACE FUNCTION content_api.bind_review_internal(
    p_course_id text, p_content_version_id text,
    p_actor_user_id text, p_request_id text, p_path text
) RETURNS TABLE(binding_id text, status text, replayed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $bind$
DECLARE
    v_version public.content_versions%ROWTYPE;
    v_existing public.course_path_content_bindings%ROWTYPE;
    v_audit public.audit_events%ROWTYPE;
    v_binding_id text;
    v_action text := 'content.' || p_path || '_review_bind';
BEGIN
    IF p_course_id IS NULL OR p_content_version_id IS NULL OR p_actor_user_id IS NULL
       OR p_request_id IS NULL OR length(p_request_id) NOT BETWEEN 1 AND 36
       OR btrim(p_request_id) <> p_request_id OR p_request_id = ''
       OR p_path IS NULL OR p_path NOT IN ('course_current','exam_408') THEN
        RAISE EXCEPTION 'content_review_invalid_request';
    END IF;
    -- Same order as the runtime authority lock; request identity is global.
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:content-review-request:' || p_request_id, 0));
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:learning-path-authority:' || p_course_id || ':' || p_path, 0));
    PERFORM 1 FROM public.users AS u
    WHERE u.id = p_actor_user_id AND u.status = 'active' AND u.deleted_at IS NULL
    FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'content_review_actor_denied'; END IF;
    PERFORM 1 FROM public.user_roles AS ur JOIN public.roles AS r ON r.id=ur.role_id
    WHERE ur.user_id=p_actor_user_id AND r.code='admin'
      AND ur.scope_type='system' AND ur.scope_id IS NULL
    FOR SHARE OF ur;
    IF NOT FOUND THEN RAISE EXCEPTION 'content_review_actor_denied'; END IF;
    PERFORM 1 FROM public.courses AS c WHERE c.id=p_course_id AND c.status='active'
    FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'content_review_course_unavailable'; END IF;
    -- Serializes attempts to use one version in different courses.
    SELECT * INTO v_version FROM public.content_versions AS cv
    WHERE cv.id=p_content_version_id FOR UPDATE;
    IF NOT FOUND OR v_version.status <> 'staging'
       OR v_version.validation_status <> 'ready' OR v_version.teacher_approved
       OR v_version.materialization_sha256 IS NULL
       OR v_version.materialization_sha256 !~ '^[0-9a-f]{64}$'
       OR v_version.workbook_sha256 !~ '^[0-9a-f]{64}$'
       OR v_version.assets_sha256 !~ '^[0-9a-f]{64}$'
       OR (v_version.validation_report::jsonb #>> '{gates,source_integrity}') IS DISTINCT FROM 'passed'
       OR (v_version.validation_report::jsonb #>> '{gates,teacher_parameters}') IS DISTINCT FROM 'passed'
       OR (p_path='course_current' AND
           (v_version.validation_report::jsonb #>> '{content_origin,course_path}') = 'exam_408')
       OR (p_path='exam_408' AND (
           (v_version.validation_report::jsonb #>> '{content_origin,course_path}') IS DISTINCT FROM 'exam_408'
           OR (v_version.validation_report::jsonb #>> '{content_origin,kind}') IS DISTINCT FROM 'original'
           OR (v_version.validation_report::jsonb #>> '{content_origin,rights_status}') IS DISTINCT FROM 'owned'))
    THEN RAISE EXCEPTION 'content_review_version_not_ready'; END IF;
    IF v_version.materialization_sha256 IS DISTINCT FROM content_api.materialization_sha256(p_content_version_id)
    THEN RAISE EXCEPTION 'content_materialization_mismatch'; END IF;

    IF EXISTS (SELECT 1 FROM public.course_path_content_bindings AS b
        WHERE b.content_version_id=p_content_version_id AND b.course_id<>p_course_id)
    THEN RAISE EXCEPTION 'content_review_cross_course'; END IF;
    SELECT * INTO v_audit FROM public.audit_events AS a
    WHERE a.action IN ('content.course_current_review_bind','content.exam_408_review_bind')
        AND a.request_id=p_request_id
    ORDER BY a.created_at, a.id LIMIT 1;
    IF FOUND THEN
        IF v_audit.action IS DISTINCT FROM v_action
           OR v_audit.actor_user_id IS DISTINCT FROM p_actor_user_id
           OR (v_audit.details::jsonb ->> 'course_id') IS DISTINCT FROM p_course_id
           OR (v_audit.details::jsonb ->> 'content_version_id') IS DISTINCT FROM p_content_version_id
        THEN RAISE EXCEPTION 'content_review_request_conflict'; END IF;
        SELECT * INTO v_existing FROM public.course_path_content_bindings AS b
        WHERE b.id=v_audit.resource_id AND b.course_id=p_course_id
          AND b.content_version_id=p_content_version_id AND b.path_type=p_path
          AND b.bound_by_user_id=p_actor_user_id;
        IF NOT FOUND OR v_existing.status <> 'draft'
           OR (v_audit.details::jsonb ->> 'materialization_sha256') IS DISTINCT FROM v_version.materialization_sha256
           OR (v_audit.details::jsonb ->> 'workbook_sha256') IS DISTINCT FROM v_version.workbook_sha256
           OR (v_audit.details::jsonb ->> 'assets_sha256') IS DISTINCT FROM v_version.assets_sha256
        THEN RAISE EXCEPTION 'content_review_stale_request'; END IF;
        RETURN QUERY SELECT v_existing.id::text, v_existing.status::text, true;
        RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM public.course_path_content_bindings AS b
        WHERE b.course_id=p_course_id AND b.path_type=p_path AND b.status='draft')
    THEN
        IF p_path='course_current' THEN RAISE EXCEPTION 'content_review_draft_conflict'; END IF;
        UPDATE public.course_path_content_bindings AS b SET status='retired'
        WHERE b.course_id=p_course_id AND b.path_type=p_path AND b.status='draft';
    END IF;
    v_binding_id := pg_catalog.gen_random_uuid()::text;
    INSERT INTO public.course_path_content_bindings
        (id,course_id,path_type,content_version_id,status,bound_at,bound_by_user_id)
    VALUES (v_binding_id,p_course_id,p_path,p_content_version_id,'draft',
        pg_catalog.now(),p_actor_user_id);
    INSERT INTO public.audit_events
        (id,actor_user_id,action,outcome,resource_type,resource_id,request_id,details,created_at)
    VALUES (pg_catalog.gen_random_uuid()::text,p_actor_user_id,v_action,
        'succeeded','course_path_content_binding',v_binding_id,p_request_id,
        pg_catalog.json_build_object('course_id',p_course_id,'content_version_id',p_content_version_id,
            'path_type',p_path,'teacher_approved',false,
            'materialization_sha256',v_version.materialization_sha256,
            'workbook_sha256',v_version.workbook_sha256,'assets_sha256',v_version.assets_sha256),
        pg_catalog.now());
    RETURN QUERY SELECT v_binding_id, 'draft'::text, false;
END
$bind$;
ALTER FUNCTION content_api.bind_review_internal(text,text,text,text,text)
    OWNER TO os_agent_content_review_owner;
REVOKE ALL ON FUNCTION content_api.bind_review_internal(text,text,text,text,text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION content_api.bind_course_current_review(text,text,text,text)
RETURNS TABLE(binding_id text,status text,replayed boolean)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog
AS 'SELECT * FROM content_api.bind_review_internal($1,$2,$3,$4,''course_current'')';
ALTER FUNCTION content_api.bind_course_current_review(text,text,text,text)
    OWNER TO os_agent_content_review_owner;
REVOKE ALL ON FUNCTION content_api.bind_course_current_review(text,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION content_api.bind_course_current_review(text,text,text,text)
    TO os_agent_content_review;

CREATE OR REPLACE FUNCTION content_api.bind_exam_408_review(text,text,text,text)
RETURNS TABLE(binding_id text,status text,replayed boolean)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog
AS 'SELECT * FROM content_api.bind_review_internal($1,$2,$3,$4,''exam_408'')';
ALTER FUNCTION content_api.bind_exam_408_review(text,text,text,text) OWNER TO os_agent_content_review_owner;
REVOKE ALL ON FUNCTION content_api.bind_exam_408_review(text,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION content_api.bind_exam_408_review(text,text,text,text) TO os_agent_content_review;

DO $approval_roles$
DECLARE m record;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='os_agent_content_approval_owner') THEN
        CREATE ROLE os_agent_content_approval_owner NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='os_agent_content_approval') THEN
        CREATE ROLE os_agent_content_approval LOGIN;
    END IF;
    FOR m IN SELECT a.rolname AS parent,b.rolname AS child FROM pg_catalog.pg_auth_members x
        JOIN pg_catalog.pg_roles a ON a.oid=x.roleid JOIN pg_catalog.pg_roles b ON b.oid=x.member
        WHERE a.rolname IN ('os_agent_content_approval','os_agent_content_approval_owner')
           OR b.rolname IN ('os_agent_content_approval','os_agent_content_approval_owner')
    LOOP EXECUTE pg_catalog.format('REVOKE %I FROM %I',m.parent,m.child); END LOOP;
END
$approval_roles$;
ALTER ROLE os_agent_content_approval_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_content_approval LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
REVOKE ALL ON SCHEMA public,content_api FROM os_agent_content_approval;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM os_agent_content_approval,os_agent_content_approval_owner;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM os_agent_content_approval,os_agent_content_approval_owner;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public,content_api FROM os_agent_content_approval;
DO $approval_columns$
DECLARE t record;
BEGIN
    FOR t IN SELECT c.relname,pg_catalog.string_agg(pg_catalog.quote_ident(a.attname),',') AS cols
        FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
        WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
        GROUP BY c.relname
    LOOP EXECUTE pg_catalog.format('REVOKE ALL (%s) ON public.%I FROM os_agent_content_approval,os_agent_content_approval_owner',t.cols,t.relname); END LOOP;
    IF pg_catalog.has_schema_privilege('os_agent_content_approval','public','CREATE')
       OR EXISTS (SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_roles r ON r.oid=c.relowner
           WHERE r.rolname IN ('os_agent_content_approval','os_agent_content_approval_owner'))
       OR EXISTS (SELECT 1 FROM pg_catalog.pg_namespace n JOIN pg_catalog.pg_roles r ON r.oid=n.nspowner
           WHERE r.rolname IN ('os_agent_content_approval','os_agent_content_approval_owner'))
       OR EXISTS (SELECT 1 FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_roles r ON r.oid=p.proowner
           WHERE r.rolname='os_agent_content_approval' OR (r.rolname='os_agent_content_approval_owner'
           AND p.oid IS DISTINCT FROM pg_catalog.to_regprocedure(
               'content_api.approve_content_version(text,text,text,text,text,text,text)')))
    THEN RAISE EXCEPTION 'content approval role owns unexpected objects; operator repair required'; END IF;
END
$approval_columns$;
GRANT USAGE ON SCHEMA public,content_api TO os_agent_content_approval,os_agent_content_approval_owner;
GRANT SELECT ON public.content_versions TO os_agent_content_approval;
GRANT SELECT ON public.users,public.roles,public.user_roles,public.courses,
    public.content_versions,public.course_path_content_bindings TO os_agent_content_approval_owner;
GRANT UPDATE(id) ON public.users,public.roles,public.user_roles,public.courses,
    public.course_path_content_bindings TO os_agent_content_approval_owner;
GRANT UPDATE(status,teacher_approved,validation_report,materialization_sha256)
    ON public.content_versions TO os_agent_content_approval_owner;
GRANT UPDATE(parameter_status) ON public.learning_stages,public.stage_blueprints TO os_agent_content_approval_owner;
GRANT UPDATE(rule_status) ON public.remediation_routes TO os_agent_content_approval_owner;
GRANT INSERT ON public.audit_events TO os_agent_content_approval_owner;
GRANT SELECT ON public.audit_events TO os_agent_content_approval_owner;
GRANT SELECT ON public.content_assets,public.content_staging_rows,public.knowledge_points,
    public.knowledge_relations,public.layered_contents,public.teaching_content_blocks,
    public.questions,public.question_governance,public.rubrics,public.learning_stages,
    public.learning_stage_knowledge_points,public.stage_blueprints,public.remediation_routes,
    public.question_knowledge_points TO os_agent_content_review_owner,os_agent_content_approval_owner;
GRANT SELECT ON public.course_path_content_bindings TO os_agent_content_review;

CREATE OR REPLACE FUNCTION content_api.approve_content_version(
    p_content_version_id text,p_teacher_user_id text,p_workbook_sha256 text,p_assets_sha256 text,
    p_materialization_sha256 text,p_approval_file_sha256 text,p_request_id text
) RETURNS TABLE(content_version_id text,status text,teacher_approved boolean,replayed boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog
AS $approve$
DECLARE
    raw text := pg_catalog.current_setting('content_api.approval_json',true);
    payload jsonb;
    v public.content_versions%ROWTYPE;
    binding public.course_path_content_bindings%ROWTYPE;
    evidence jsonb;
    decisions text[] := ARRAY['approved','modified','approved_with_modification'];
    i integer;
    course text;
BEGIN
    PERFORM pg_catalog.set_config('content_api.approval_json','',true);
    IF raw IS NULL OR pg_catalog.octet_length(raw) NOT BETWEEN 2 AND 1048576
       OR p_request_id IS NULL OR length(p_request_id) NOT BETWEEN 1 AND 36
       OR btrim(p_request_id) <> p_request_id OR p_request_id=''
       OR p_approval_file_sha256 IS DISTINCT FROM pg_catalog.encode(
           pg_catalog.sha256(pg_catalog.convert_to(raw,'UTF8')),'hex')
    THEN RAISE EXCEPTION 'content_approval_invalid_record'; END IF;
    BEGIN payload := raw::jsonb;
    EXCEPTION WHEN invalid_text_representation THEN RAISE EXCEPTION 'content_approval_invalid_record'; END;
    IF pg_catalog.jsonb_typeof(payload) IS DISTINCT FROM 'object'
       OR payload->>'schema_version' IS DISTINCT FROM '1.0'
       OR payload->>'approval_status' IS DISTINCT FROM 'approved'
       OR payload#>>'{approved_by,user_id}' IS DISTINCT FROM p_teacher_user_id
       OR p_teacher_user_id IS NULL
       OR payload->>'workbook_sha256' IS DISTINCT FROM p_workbook_sha256
       OR payload->>'assets_sha256' IS DISTINCT FROM p_assets_sha256
       OR payload->>'materialization_sha256' IS DISTINCT FROM p_materialization_sha256
       OR coalesce(payload->>'course_id','')=''
       OR coalesce(btrim(payload#>>'{approved_by,name}'),'')=''
       OR coalesce(btrim(payload#>>'{approved_by,organization}'),'')=''
       OR coalesce(btrim(payload#>>'{approved_by,role}'),'')=''
       OR coalesce(payload#>>'{approved_by,approved_at}','') !~ '^\d{4}-\d{2}-\d{2}'
    THEN RAISE EXCEPTION 'content_approval_invalid_record'; END IF;
    BEGIN PERFORM (left(payload#>>'{approved_by,approved_at}',10))::date;
    EXCEPTION WHEN datetime_field_overflow OR invalid_datetime_format THEN
        RAISE EXCEPTION 'content_approval_invalid_record'; END;
    FOR i IN 1..10 LOOP
        IF coalesce(payload#>>ARRAY['decisions','mastery_rules','MR-'||lpad(i::text,2,'0'),'decision'],'') <> ALL(decisions)
        THEN RAISE EXCEPTION 'content_approval_decisions_incomplete'; END IF;
    END LOOP;
    IF coalesce(payload#>>'{decisions,stage_blueprints,decision}','') <> ALL(decisions)
       OR coalesce(payload#>>'{decisions,remediation_routes,decision}','') <> ALL(decisions)
    THEN RAISE EXCEPTION 'content_approval_decisions_incomplete'; END IF;
    course := payload->>'course_id';
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:content-approval-request:'||p_request_id,0));
    IF EXISTS (SELECT 1 FROM public.audit_events a
        WHERE a.action='content.teacher_approved' AND a.request_id=p_request_id
          AND (a.resource_id IS DISTINCT FROM p_content_version_id
            OR a.actor_user_id IS DISTINCT FROM p_teacher_user_id
            OR a.details::jsonb->>'course_id' IS DISTINCT FROM course
            OR a.details::jsonb->>'approval_file_sha256' IS DISTINCT FROM p_approval_file_sha256))
    THEN RAISE EXCEPTION 'content_approval_request_conflict'; END IF;
    SELECT * INTO binding FROM public.course_path_content_bindings b
    WHERE b.course_id=course AND b.content_version_id=p_content_version_id
        AND b.status IN ('draft','active') ORDER BY b.status LIMIT 1;
    IF NOT FOUND THEN RAISE EXCEPTION 'content_approval_binding_missing'; END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
        'os-agent:learning-path-authority:'||course||':'||binding.path_type,0));
    PERFORM 1 FROM public.users u WHERE u.id=p_teacher_user_id AND u.status='active'
        AND u.deleted_at IS NULL FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'content_approval_teacher_denied'; END IF;
    PERFORM 1 FROM public.user_roles ur JOIN public.roles r ON r.id=ur.role_id
        WHERE ur.user_id=p_teacher_user_id AND ur.scope_type='course' AND ur.scope_id=course
          AND r.code='teacher' FOR SHARE OF ur,r;
    IF NOT FOUND THEN RAISE EXCEPTION 'content_approval_teacher_denied'; END IF;
    PERFORM 1 FROM public.courses c WHERE c.id=course AND c.status='active' FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'content_approval_teacher_denied'; END IF;
    SELECT * INTO v FROM public.content_versions cv WHERE cv.id=p_content_version_id FOR UPDATE;
    PERFORM 1 FROM public.course_path_content_bindings b
        WHERE b.id=binding.id AND b.status=binding.status FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'content_approval_binding_missing'; END IF;
    IF v.validation_status IS DISTINCT FROM 'ready' OR v.status NOT IN ('staging','approved','published')
       OR v.validation_report::jsonb#>>'{gates,source_integrity}' IS DISTINCT FROM 'passed'
       OR v.validation_report::jsonb#>>'{gates,teacher_parameters}' IS DISTINCT FROM 'passed'
       OR v.label IS DISTINCT FROM payload->>'content_version'
    THEN RAISE EXCEPTION 'content_approval_version_not_ready'; END IF;
    IF (v.status='published' AND (binding.status<>'active' OR NOT EXISTS (
        SELECT 1 FROM public.courses c WHERE c.id=course AND
          (binding.path_type='exam_408' OR c.current_content_version_id=v.id))))
       OR (v.status<>'published' AND binding.status<>'draft')
    THEN RAISE EXCEPTION 'content_approval_binding_missing'; END IF;
    IF v.workbook_sha256 IS DISTINCT FROM p_workbook_sha256
       OR v.assets_sha256 IS DISTINCT FROM p_assets_sha256
       OR v.materialization_sha256 IS DISTINCT FROM content_api.materialization_sha256(v.id)
    THEN RAISE EXCEPTION 'content_approval_hash_mismatch'; END IF;
    evidence := v.validation_report::jsonb->'teacher_approval';
    IF v.status IN ('approved','published') AND v.teacher_approved THEN
        IF evidence->>'approval_file_sha256' IS DISTINCT FROM p_approval_file_sha256
           OR evidence->>'request_id' IS DISTINCT FROM p_request_id
           OR evidence->>'materialization_sha256' IS DISTINCT FROM p_materialization_sha256
           OR evidence#>>'{approved_by,user_id}' IS DISTINCT FROM p_teacher_user_id
           OR evidence->>'binding_id' IS DISTINCT FROM binding.id
        THEN RAISE EXCEPTION 'content_approval_record_conflict'; END IF;
        RETURN QUERY SELECT v.id::text,v.status::text,true,true; RETURN;
    END IF;
    IF v.status NOT IN ('staging','published') OR v.teacher_approved OR evidence IS NOT NULL
    THEN RAISE EXCEPTION 'content_approval_record_conflict'; END IF;
    IF v.materialization_sha256 IS DISTINCT FROM p_materialization_sha256
    THEN RAISE EXCEPTION 'content_approval_hash_mismatch'; END IF;
    IF v.status='published' THEN
        IF EXISTS(SELECT 1 FROM public.learning_stages s WHERE s.content_version_id=v.id
            AND s.parameter_status NOT IN ('approved','excluded'))
           OR EXISTS(SELECT 1 FROM public.stage_blueprints s WHERE s.content_version_id=v.id
            AND s.parameter_status NOT IN ('approved','excluded'))
           OR EXISTS(SELECT 1 FROM public.remediation_routes r WHERE r.content_version_id=v.id
            AND r.rule_status NOT IN ('approved','excluded'))
        THEN RAISE EXCEPTION 'content_approval_runtime_parameters_not_canonical'; END IF;
    ELSE
    UPDATE public.learning_stages SET parameter_status='approved'
        WHERE public.learning_stages.content_version_id=v.id AND parameter_status<>'excluded';
    UPDATE public.stage_blueprints SET parameter_status='approved'
        WHERE public.stage_blueprints.content_version_id=v.id AND parameter_status<>'excluded';
    UPDATE public.remediation_routes SET rule_status='approved'
        WHERE public.remediation_routes.content_version_id=v.id AND rule_status<>'excluded';
    END IF;
    UPDATE public.content_versions cv SET status=CASE WHEN v.status='published' THEN 'published' ELSE 'approved' END,
        teacher_approved=true,
        materialization_sha256=content_api.materialization_sha256(v.id),
        validation_report=(cv.validation_report::jsonb || pg_catalog.jsonb_build_object('teacher_approval',
            payload || pg_catalog.jsonb_build_object('approval_file_sha256',p_approval_file_sha256,
                'request_id',p_request_id,'binding_id',binding.id)))::json
        WHERE cv.id=v.id;
    INSERT INTO public.audit_events(id,actor_user_id,action,outcome,resource_type,resource_id,request_id,details,created_at)
        VALUES(pg_catalog.gen_random_uuid()::text,p_teacher_user_id,'content.teacher_approved','succeeded',
            'content_version',v.id,p_request_id,pg_catalog.json_build_object(
                'course_id',course,'binding_id',binding.id,'approval_file_sha256',p_approval_file_sha256),pg_catalog.now());
    RETURN QUERY SELECT v.id::text,CASE WHEN v.status='published' THEN 'published'::text ELSE 'approved'::text END,true,false;
END
$approve$;
ALTER FUNCTION content_api.approve_content_version(text,text,text,text,text,text,text)
    OWNER TO os_agent_content_approval_owner;
REVOKE ALL ON FUNCTION content_api.approve_content_version(text,text,text,text,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION content_api.approve_content_version(text,text,text,text,text,text,text)
    TO os_agent_content_approval;

-- Importers may author unbound staging rows, but cannot approve or mutate a
-- reviewed candidate. Parent-row locking serializes edits with binding/approval.
CREATE OR REPLACE FUNCTION content_api.guard_content_authoring()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog
AS $freeze$
DECLARE ids text[] := ARRAY[]::text[]; v record;
BEGIN
    IF current_user <> 'os_agent_content' THEN RETURN coalesce(NEW,OLD); END IF;
    IF TG_TABLE_NAME='content_versions' THEN
        IF TG_OP='INSERT' THEN
            IF NEW.status IS DISTINCT FROM 'staging' OR NEW.teacher_approved IS DISTINCT FROM false
               OR NEW.validation_report::jsonb->'teacher_approval' IS NOT NULL
            THEN RAISE EXCEPTION 'content author cannot insert approval' USING ERRCODE='42501'; END IF;
            RETURN NEW;
        END IF;
        ids := ARRAY[OLD.id];
        IF TG_OP='UPDATE' AND (NEW.status IS DISTINCT FROM OLD.status
            OR NEW.teacher_approved IS DISTINCT FROM OLD.teacher_approved
            OR NEW.validation_report::jsonb->'teacher_approval' IS NOT NULL)
        THEN RAISE EXCEPTION 'content author cannot approve' USING ERRCODE='42501'; END IF;
    ELSIF TG_TABLE_NAME='question_knowledge_points' THEN
        IF TG_OP<>'INSERT' THEN
            ids := ids || ARRAY(SELECT q.content_version_id::text FROM public.questions q WHERE q.id=OLD.question_id);
        END IF;
        IF TG_OP<>'DELETE' THEN
            ids := ids || ARRAY(SELECT q.content_version_id::text FROM public.questions q WHERE q.id=NEW.question_id);
        END IF;
    ELSE
        IF TG_OP<>'INSERT' THEN ids := ids || OLD.content_version_id::text; END IF;
        IF TG_OP<>'DELETE' THEN ids := ids || NEW.content_version_id::text; END IF;
    END IF;
    FOR v IN SELECT cv.id,cv.status FROM public.content_versions cv
        WHERE cv.id=ANY(ids) ORDER BY cv.id FOR UPDATE
    LOOP
        IF v.status<>'staging' OR EXISTS(SELECT 1 FROM public.course_path_content_bindings b
            WHERE b.content_version_id=v.id)
        THEN RAISE EXCEPTION 'reviewed content is immutable to author' USING ERRCODE='42501'; END IF;
    END LOOP;
    RETURN coalesce(NEW,OLD);
END
$freeze$;
REVOKE ALL ON FUNCTION content_api.guard_content_authoring() FROM PUBLIC;
DO $triggers$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['content_versions','content_assets','content_staging_rows',
        'knowledge_points','knowledge_relations','layered_contents','teaching_content_blocks',
        'questions','question_governance','rubrics','learning_stages','learning_stage_knowledge_points',
        'stage_blueprints','remediation_routes','question_knowledge_points']
    LOOP
        EXECUTE pg_catalog.format('CREATE OR REPLACE TRIGGER os_agent_content_review_freeze '
            'BEFORE INSERT OR UPDATE OR DELETE ON public.%I FOR EACH ROW '
            'EXECUTE FUNCTION content_api.guard_content_authoring()',t);
    END LOOP;
END
$triggers$;
