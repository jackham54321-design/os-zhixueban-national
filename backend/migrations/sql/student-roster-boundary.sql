-- Narrow roster operations. The application roles do not get table access.
REVOKE ALL ON public.student_roster_entries FROM PUBLIC, os_agent_runtime, os_agent_identity;
GRANT SELECT ON public.student_roster_entries TO os_agent_identity_owner;
GRANT UPDATE (bound_user_id) ON public.student_roster_entries TO os_agent_identity_owner;
GRANT SELECT (bound_user_id) ON public.student_roster_entries TO os_agent_privacy;
GRANT SELECT (course_id, student_number, full_name) ON public.student_roster_entries
    TO os_agent_provision;
GRANT INSERT (id, course_id, student_number, full_name, created_at)
    ON public.student_roster_entries TO os_agent_provision;
GRANT SELECT ON public.pilot_consent_events, public.data_deletion_requests
    TO os_agent_identity_owner;
GRANT INSERT ON public.pilot_consent_events TO os_agent_identity_owner;

CREATE OR REPLACE FUNCTION identity_api.student_roster_course_active(p_course text)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $function$
    SELECT EXISTS (SELECT 1 FROM public.courses c WHERE c.id = p_course AND c.status = 'active')
$function$;

CREATE OR REPLACE FUNCTION identity_api.student_roster_bound(p_token text, p_user text, p_course text)
RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $function$
    SELECT EXISTS (
        SELECT 1 FROM public.access_tokens t
        JOIN public.users u ON u.id = t.user_id
        JOIN public.student_roster_entries r ON r.bound_user_id = u.id
        JOIN public.enrollments e ON e.user_id = u.id AND e.course_id = r.course_id
        WHERE t.id = p_token AND u.id = p_user AND t.status = 'active'
          AND t.revoked_at IS NULL AND t.expires_at > pg_catalog.clock_timestamp()
          AND u.status = 'active' AND u.deleted_at IS NULL AND e.status = 'active'
          AND r.course_id = p_course
    )
$function$;

CREATE OR REPLACE FUNCTION identity_api.bind_student_roster(
    p_token text, p_user text, p_course text, p_number text, p_name text, p_version text, p_sha text
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $function$
DECLARE
    v_roster record;
    v_found boolean := false;
    v_decision text;
    v_consent_version text;
    v_policy_sha text;
BEGIN
    IF p_version <> 'teacher-progress-v1' OR p_sha !~ '^[0-9a-f]{64}$'
       OR pg_catalog.length(p_number) NOT BETWEEN 1 AND 80
       OR pg_catalog.length(p_name) NOT BETWEEN 1 AND 120 THEN
        RETURN 'unavailable';
    END IF;
    PERFORM 1 FROM public.access_tokens t
    JOIN public.users u ON u.id = t.user_id
    WHERE t.id = p_token AND u.id = p_user AND t.status = 'active'
      AND t.revoked_at IS NULL AND t.expires_at > pg_catalog.clock_timestamp()
      AND u.status = 'active' AND u.deleted_at IS NULL FOR UPDATE OF t;
    IF NOT FOUND THEN RETURN 'unavailable'; END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.user_roles ur JOIN public.roles role ON role.id = ur.role_id
        WHERE ur.user_id = p_user AND role.code = 'student'
          AND ((ur.scope_type = 'system' AND ur.scope_id IS NULL)
               OR (ur.scope_type = 'course' AND ur.scope_id = p_course))
    ) THEN RETURN 'not_matched'; END IF;
    SELECT c.decision, c.consent_version, c.policy_sha256
    INTO v_decision, v_consent_version, v_policy_sha
    FROM public.pilot_consent_events c WHERE c.user_id = p_user
    ORDER BY c.occurred_at DESC, c.id DESC LIMIT 1;
    IF v_decision IS DISTINCT FROM 'granted' OR v_consent_version IS DISTINCT FROM p_version
       OR v_policy_sha IS DISTINCT FROM p_sha
       OR EXISTS (SELECT 1 FROM public.data_deletion_requests d
                  WHERE d.user_id = p_user AND d.status IN ('pending', 'in_progress')) THEN
        RETURN 'consent_required';
    END IF;
    FOR v_roster IN
        SELECT r.id, r.bound_user_id FROM public.student_roster_entries r
        JOIN public.enrollments e ON e.course_id = r.course_id
        WHERE e.user_id = p_user AND e.status = 'active' AND r.course_id = p_course
          AND r.student_number = p_number AND r.full_name = p_name
        ORDER BY r.course_id FOR UPDATE OF r
    LOOP
        v_found := true;
        IF v_roster.bound_user_id IS NOT NULL AND v_roster.bound_user_id <> p_user THEN
            RAISE EXCEPTION USING ERRCODE = 'ZX001', MESSAGE = 'roster_not_matched';
        END IF;
        UPDATE public.student_roster_entries SET bound_user_id = p_user WHERE id = v_roster.id;
    END LOOP;
    IF NOT v_found THEN RETURN 'not_matched'; END IF;
    RETURN 'ok';
EXCEPTION WHEN unique_violation OR SQLSTATE 'ZX001' THEN
    RETURN 'not_matched';
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.register_student_matched(
    p_email text, p_code_digest text, p_password_hash text, p_course_code text,
    p_token_digest text, p_ttl smallint, p_request_id text, p_number text, p_name text,
    p_version text, p_sha text, p_course text
) RETURNS TABLE(result_code text, user_id text, course_id text, token_id text,
                expires_at timestamptz, roles jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $function$
DECLARE
    v_result record;
    v_binding text;
    v_course_code text;
BEGIN
    IF p_version <> 'teacher-progress-v1' OR p_sha !~ '^[0-9a-f]{64}$' THEN
        RETURN QUERY SELECT 'registration_unavailable'::text, NULL::text, NULL::text,
            NULL::text, NULL::timestamptz, NULL::jsonb;
        RETURN;
    END IF;
    SELECT c.code INTO v_course_code FROM public.courses c
    WHERE c.id = p_course AND c.status = 'active';
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'course_unavailable'::text, NULL::text, NULL::text,
            NULL::text, NULL::timestamptz, NULL::jsonb;
        RETURN;
    END IF;
    SELECT * INTO v_result FROM identity_api.register_student(
        p_email, p_code_digest, p_password_hash, v_course_code, p_token_digest, p_ttl, p_request_id
    );
    IF v_result.result_code <> 'ok' THEN
        RETURN QUERY SELECT v_result.result_code, v_result.user_id, v_result.course_id,
            v_result.token_id, v_result.expires_at, v_result.roles;
        RETURN;
    END IF;
    IF v_result.course_id IS DISTINCT FROM p_course THEN
        RAISE EXCEPTION USING ERRCODE = 'ZX002', MESSAGE = 'roster_not_matched';
    END IF;
    INSERT INTO public.pilot_consent_events (
        id, user_id, consent_version, policy_sha256, decision, adult_confirmed,
        evidence_digest, recorded_via, occurred_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text, v_result.user_id, p_version, p_sha, 'granted', false,
        NULL, 'registration', pg_catalog.clock_timestamp()
    );
    v_binding := identity_api.bind_student_roster(
        v_result.token_id, v_result.user_id, p_course, p_number, p_name, p_version, p_sha
    );
    IF v_binding <> 'ok' THEN
        RAISE EXCEPTION USING ERRCODE = 'ZX002', MESSAGE = 'roster_not_matched';
    END IF;
    RETURN QUERY SELECT v_result.result_code, v_result.user_id, v_result.course_id,
        v_result.token_id, v_result.expires_at, v_result.roles;
EXCEPTION WHEN SQLSTATE 'ZX002' THEN
    RETURN QUERY SELECT 'student_roster_not_matched'::text, NULL::text, NULL::text,
        NULL::text, NULL::timestamptz, NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.teacher_roster_identities(
    p_token text, p_teacher text, p_course text, p_students text[], p_version text, p_sha text
) RETURNS TABLE(user_id text, student_number text, full_name text)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $function$
    SELECT r.bound_user_id::text, r.student_number::text, r.full_name::text
    FROM public.student_roster_entries r
    JOIN public.enrollments e ON e.user_id = r.bound_user_id AND e.course_id = r.course_id
    JOIN public.users u ON u.id = r.bound_user_id
    JOIN LATERAL (
        SELECT c.decision, c.consent_version, c.policy_sha256
        FROM public.pilot_consent_events c WHERE c.user_id = u.id
        ORDER BY c.occurred_at DESC, c.id DESC LIMIT 1
    ) c ON true
    WHERE p_version = 'teacher-progress-v1' AND p_sha ~ '^[0-9a-f]{64}$'
      AND pg_catalog.cardinality(p_students) <= 100
      AND r.course_id = p_course AND r.bound_user_id = ANY(p_students)
      AND e.status = 'active' AND u.status = 'active' AND u.deleted_at IS NULL
      AND EXISTS (
          SELECT 1 FROM public.user_roles ur
          JOIN public.roles student_role ON student_role.id = ur.role_id
          WHERE ur.user_id = u.id AND student_role.code = 'student'
            AND ((ur.scope_type = 'system' AND ur.scope_id IS NULL)
                 OR (ur.scope_type = 'course' AND ur.scope_id = p_course))
      )
      AND c.decision = 'granted' AND c.consent_version = p_version AND c.policy_sha256 = p_sha
      AND NOT EXISTS (SELECT 1 FROM public.data_deletion_requests d WHERE d.user_id = u.id
                      AND d.status IN ('pending', 'in_progress'))
      AND EXISTS (
          SELECT 1 FROM public.access_tokens t
          JOIN public.users teacher ON teacher.id = t.user_id
          JOIN public.user_roles ur ON ur.user_id = teacher.id
          JOIN public.roles role ON role.id = ur.role_id AND role.code = 'teacher'
          WHERE t.id = p_token AND teacher.id = p_teacher AND t.status = 'active'
            AND t.revoked_at IS NULL AND t.expires_at > pg_catalog.clock_timestamp()
            AND teacher.status = 'active' AND teacher.deleted_at IS NULL
            AND ((ur.scope_type = 'system' AND ur.scope_id IS NULL)
                 OR (ur.scope_type = 'course' AND ur.scope_id = p_course))
      )
$function$;

ALTER FUNCTION identity_api.student_roster_course_active(text) OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.student_roster_bound(text, text, text) OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.bind_student_roster(text, text, text, text, text, text, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.register_student_matched(text, text, text, text, text, smallint,
    text, text, text, text, text, text) OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.teacher_roster_identities(text, text, text, text[], text, text)
    OWNER TO os_agent_identity_owner;
REVOKE ALL ON FUNCTION identity_api.student_roster_course_active(text),
    identity_api.student_roster_bound(text, text, text),
    identity_api.bind_student_roster(text, text, text, text, text, text, text),
    identity_api.register_student_matched(text, text, text, text, text, smallint,
        text, text, text, text, text, text),
    identity_api.teacher_roster_identities(text, text, text, text[], text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION identity_api.student_roster_course_active(text),
    identity_api.student_roster_bound(text, text, text),
    identity_api.bind_student_roster(text, text, text, text, text, text, text),
    identity_api.register_student_matched(text, text, text, text, text, smallint,
        text, text, text, text, text, text),
    identity_api.teacher_roster_identities(text, text, text, text[], text, text)
    TO os_agent_identity;
GRANT EXECUTE ON FUNCTION identity_api.student_roster_course_active(text),
    identity_api.student_roster_bound(text, text, text),
    identity_api.teacher_roster_identities(text, text, text, text[], text, text)
    TO os_agent_runtime;
