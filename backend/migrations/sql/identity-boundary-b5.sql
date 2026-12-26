-- Narrow PostgreSQL identity API for the public-facing services.
--
-- This file is intentionally idempotent.  It is installed by the migration
-- owner after the schema expand step and before broad runtime identity rights
-- are revoked.  Every application-facing function is SECURITY DEFINER, has a
-- fixed pg_catalog search path, and uses fully-qualified objects only.

DO $roles$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles
        WHERE rolname = 'os_agent_identity_owner'
    ) THEN
        CREATE ROLE os_agent_identity_owner NOLOGIN NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles
        WHERE rolname = 'os_agent_identity'
    ) THEN
        CREATE ROLE os_agent_identity LOGIN NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
END
$roles$;

ALTER ROLE os_agent_identity_owner NOLOGIN NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_identity LOGIN NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
DO $memberships$
DECLARE
    membership record;
BEGIN
    FOR membership IN
        SELECT parent.rolname AS parent_name, child.rolname AS child_name
        FROM pg_catalog.pg_auth_members member
        JOIN pg_catalog.pg_roles parent ON parent.oid = member.roleid
        JOIN pg_catalog.pg_roles child ON child.oid = member.member
        WHERE parent.rolname IN ('os_agent_identity_owner', 'os_agent_identity')
           OR child.rolname IN (
               'os_agent_identity_owner', 'os_agent_identity', 'os_agent_runtime'
           )
    LOOP
        EXECUTE
            'REVOKE ' || pg_catalog.quote_ident(membership.parent_name)
            || ' FROM ' || pg_catalog.quote_ident(membership.child_name);
    END LOOP;
END
$memberships$;

CREATE SCHEMA IF NOT EXISTS identity_api AUTHORIZATION os_agent_identity_owner;
ALTER SCHEMA identity_api OWNER TO os_agent_identity_owner;
REVOKE ALL ON SCHEMA identity_api FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM os_agent_identity_owner, os_agent_identity,
    os_agent_runtime;
GRANT USAGE ON SCHEMA public TO os_agent_identity_owner;
GRANT USAGE ON SCHEMA identity_api TO os_agent_identity, os_agent_runtime;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM os_agent_identity_owner,
    os_agent_identity;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM os_agent_identity_owner,
    os_agent_identity;

GRANT SELECT, INSERT ON public.email_verification_codes
    TO os_agent_identity_owner;
GRANT UPDATE (used_at, delivery_status, user_id)
    ON public.email_verification_codes TO os_agent_identity_owner;
GRANT SELECT, INSERT ON public.users TO os_agent_identity_owner;
GRANT UPDATE (password_hash) ON public.users TO os_agent_identity_owner;
GRANT SELECT ON public.roles TO os_agent_identity_owner;
GRANT SELECT, INSERT ON public.user_roles TO os_agent_identity_owner;
GRANT SELECT ON public.courses TO os_agent_identity_owner;
GRANT SELECT, INSERT ON public.enrollments TO os_agent_identity_owner;
GRANT SELECT, INSERT ON public.access_tokens TO os_agent_identity_owner;
GRANT UPDATE (status, last_used_at, revoked_at)
    ON public.access_tokens TO os_agent_identity_owner;
GRANT SELECT, INSERT ON public.rate_limit_windows TO os_agent_identity_owner;
GRANT UPDATE (request_count) ON public.rate_limit_windows
    TO os_agent_identity_owner;
GRANT INSERT ON public.audit_events TO os_agent_identity_owner;

CREATE OR REPLACE FUNCTION identity_api.hit_auth_rate_limit(
    p_subject_digest text,
    p_scope text,
    p_limit_per_minute smallint
)
RETURNS TABLE(
    allowed boolean,
    request_count integer,
    retry_after_seconds integer
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_window timestamptz := pg_catalog.date_trunc('minute', pg_catalog.clock_timestamp());
    v_count integer;
BEGIN
    IF p_subject_digest !~ '^[0-9a-f]{32,36}$'
       OR pg_catalog.length(p_scope) NOT BETWEEN 1 AND 80
       OR p_limit_per_minute NOT BETWEEN 1 AND 300 THEN
        RAISE EXCEPTION 'identity_rate_limit_input_invalid';
    END IF;

    INSERT INTO public.rate_limit_windows (
        id, subject_id, scope, window_started_at, request_count
    ) VALUES (
        pg_catalog.gen_random_uuid()::text,
        p_subject_digest,
        p_scope,
        v_window,
        1
    )
    ON CONFLICT (subject_id, scope, window_started_at)
    DO UPDATE SET request_count = public.rate_limit_windows.request_count + 1
    RETURNING public.rate_limit_windows.request_count INTO v_count;

    RETURN QUERY SELECT
        v_count <= p_limit_per_minute,
        v_count,
        CASE WHEN v_count <= p_limit_per_minute THEN 0 ELSE 60 END;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.prepare_registration_code(
    p_email text,
    p_code_digest text,
    p_ttl_minutes smallint,
    p_request_id text
)
RETURNS TABLE(result_code text, code_id text, expires_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_email text := pg_catalog.lower(pg_catalog.btrim(p_email));
    v_now timestamptz := pg_catalog.clock_timestamp();
    v_code_id text;
    v_expires_at timestamptz;
BEGIN
    IF pg_catalog.length(v_email) NOT BETWEEN 3 AND 255
       OR pg_catalog.strpos(v_email, '@') <= 1
       OR p_code_digest !~ '^[0-9a-f]{64}$'
       OR p_ttl_minutes NOT BETWEEN 5 AND 60
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_registration_code_input_invalid';
    END IF;

    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:register:' || v_email, 0)
    );
    IF EXISTS (
        SELECT 1 FROM public.users AS users
        WHERE pg_catalog.lower(users.email) = v_email
    ) THEN
        RETURN QUERY SELECT 'no_change'::text, NULL::text, NULL::timestamptz;
        RETURN;
    END IF;

    UPDATE public.email_verification_codes AS codes
    SET used_at = v_now, delivery_status = 'failed'
    WHERE pg_catalog.lower(codes.email) = v_email
      AND codes.purpose = 'register'
      AND codes.used_at IS NULL;

    v_code_id := pg_catalog.gen_random_uuid()::text;
    v_expires_at := v_now + pg_catalog.make_interval(mins => p_ttl_minutes);
    INSERT INTO public.email_verification_codes (
        id, email, purpose, code_digest, expires_at, used_at,
        delivery_status, created_at
    ) VALUES (
        v_code_id, v_email, 'register', p_code_digest, v_expires_at, NULL,
        'pending', v_now
    );
    RETURN QUERY SELECT 'ok'::text, v_code_id, v_expires_at;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.prepare_password_reset_code(
    p_email text,
    p_code_digest text,
    p_ttl_minutes smallint,
    p_request_id text
)
RETURNS TABLE(result_code text, code_id text, expires_at timestamptz)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_email text := pg_catalog.lower(pg_catalog.btrim(p_email));
    v_now timestamptz := pg_catalog.clock_timestamp();
    v_code_id text;
    v_user_id text;
    v_expires_at timestamptz;
BEGIN
    IF pg_catalog.length(v_email) NOT BETWEEN 3 AND 255
       OR pg_catalog.strpos(v_email, '@') <= 1
       OR p_code_digest !~ '^[0-9a-f]{64}$'
       OR p_ttl_minutes NOT BETWEEN 5 AND 60
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_password_reset_code_input_invalid';
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:password-reset:' || v_email, 0)
    );
    SELECT users.id INTO v_user_id FROM public.users AS users
    WHERE pg_catalog.lower(users.email) = v_email
      AND users.status = 'active' AND users.deleted_at IS NULL
      AND users.password_hash IS NOT NULL;
    IF v_user_id IS NULL THEN
        RETURN QUERY SELECT 'no_change'::text, NULL::text, NULL::timestamptz;
        RETURN;
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:user:' || v_user_id, 0)
    );
    PERFORM users.id FROM public.users AS users
    WHERE users.id = v_user_id AND users.status = 'active'
      AND users.deleted_at IS NULL AND users.password_hash IS NOT NULL FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'no_change'::text, NULL::text, NULL::timestamptz;
        RETURN;
    END IF;
    v_now := pg_catalog.clock_timestamp();
    UPDATE public.email_verification_codes AS codes
    SET used_at = v_now, delivery_status = 'failed'
    WHERE pg_catalog.lower(codes.email) = v_email
      AND codes.purpose = 'password_reset' AND codes.used_at IS NULL;
    v_code_id := pg_catalog.gen_random_uuid()::text;
    v_expires_at := v_now + pg_catalog.make_interval(mins => p_ttl_minutes);
    INSERT INTO public.email_verification_codes (
        id, user_id, email, purpose, code_digest, expires_at, used_at,
        delivery_status, created_at
    ) VALUES (
        v_code_id, v_user_id, v_email, 'password_reset', p_code_digest, v_expires_at, NULL,
        'pending', v_now
    );
    RETURN QUERY SELECT 'ok'::text, v_code_id, v_expires_at;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.finalize_registration_code_delivery(
    p_code_id text,
    p_delivery_status text,
    p_request_id text
)
RETURNS TABLE(result_code text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_current_status text;
BEGIN
    IF pg_catalog.length(p_code_id) NOT BETWEEN 1 AND 36
       OR p_delivery_status NOT IN ('sent', 'failed')
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_delivery_input_invalid';
    END IF;
    SELECT codes.delivery_status INTO v_current_status
    FROM public.email_verification_codes AS codes
    WHERE codes.id = p_code_id
    FOR UPDATE;
    IF v_current_status IS NULL OR v_current_status <> 'pending' THEN
        RETURN QUERY SELECT 'delivery_state_invalid'::text;
        RETURN;
    END IF;
    UPDATE public.email_verification_codes AS codes
    SET delivery_status = p_delivery_status,
        used_at = CASE
            WHEN p_delivery_status = 'failed' THEN pg_catalog.clock_timestamp()
            ELSE codes.used_at
        END
    WHERE codes.id = p_code_id;
    RETURN QUERY SELECT 'ok'::text;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.register_student(
    p_email text,
    p_code_digest text,
    p_password_hash text,
    p_course_code text,
    p_token_digest text,
    p_token_ttl_hours smallint,
    p_request_id text
)
RETURNS TABLE(
    result_code text,
    user_id text,
    course_id text,
    token_id text,
    expires_at timestamptz,
    roles jsonb
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_email text := pg_catalog.lower(pg_catalog.btrim(p_email));
    v_now timestamptz := pg_catalog.clock_timestamp();
    v_code_id text;
    v_user_id text;
    v_course_id text;
    v_role_id text;
    v_token_id text;
    v_expires_at timestamptz;
BEGIN
    IF pg_catalog.length(v_email) NOT BETWEEN 3 AND 255
       OR pg_catalog.strpos(v_email, '@') <= 1
       OR p_code_digest !~ '^[0-9a-f]{64}$'
       OR p_password_hash !~ '^scrypt[$]131072[$]8[$]1[$][0-9a-f]{32}[$][0-9a-f]{64}$'
       OR pg_catalog.length(p_course_code) NOT BETWEEN 1 AND 64
       OR p_token_digest !~ '^[0-9a-f]{64}$'
       OR p_token_ttl_hours NOT BETWEEN 1 AND 72
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_registration_input_invalid';
    END IF;

    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:register:' || v_email, 0)
    );
    SELECT codes.id INTO v_code_id
    FROM public.email_verification_codes AS codes
    WHERE pg_catalog.lower(codes.email) = v_email
      AND codes.purpose = 'register'
      AND codes.delivery_status = 'sent'
      AND codes.used_at IS NULL
      AND codes.expires_at > v_now
      AND codes.code_digest = p_code_digest
    ORDER BY codes.created_at DESC
    LIMIT 1
    FOR UPDATE;
    IF v_code_id IS NULL THEN
        RETURN QUERY SELECT 'invalid_or_expired_code'::text,
            NULL::text, NULL::text, NULL::text, NULL::timestamptz, NULL::jsonb;
        RETURN;
    END IF;
    IF EXISTS (
        SELECT 1 FROM public.users AS users
        WHERE pg_catalog.lower(users.email) = v_email
    ) THEN
        RETURN QUERY SELECT 'email_already_registered'::text,
            NULL::text, NULL::text, NULL::text, NULL::timestamptz, NULL::jsonb;
        RETURN;
    END IF;
    SELECT courses.id INTO v_course_id
    FROM public.courses AS courses
    WHERE courses.code = p_course_code AND courses.status = 'active';
    IF v_course_id IS NULL THEN
        RETURN QUERY SELECT 'course_unavailable'::text,
            NULL::text, NULL::text, NULL::text, NULL::timestamptz, NULL::jsonb;
        RETURN;
    END IF;
    SELECT role_rows.id INTO v_role_id
    FROM public.roles AS role_rows
    WHERE role_rows.code = 'student';
    IF v_role_id IS NULL THEN
        RAISE EXCEPTION 'identity_student_role_missing';
    END IF;

    v_user_id := pg_catalog.gen_random_uuid()::text;
    v_token_id := pg_catalog.gen_random_uuid()::text;
    v_expires_at := v_now + pg_catalog.make_interval(hours => p_token_ttl_hours);
    INSERT INTO public.users (
        id, external_subject, email, password_hash, display_name,
        status, created_at, deleted_at
    ) VALUES (
        v_user_id, NULL, v_email, p_password_hash,
        pg_catalog.split_part(v_email, '@', 1), 'active', v_now, NULL
    );
    INSERT INTO public.user_roles (id, user_id, role_id, scope_type, scope_id)
    VALUES (
        pg_catalog.gen_random_uuid()::text,
        v_user_id, v_role_id, 'course', v_course_id
    );
    INSERT INTO public.enrollments (
        id, user_id, course_id, cohort_code, learning_goal, status, enrolled_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text,
        v_user_id, v_course_id, NULL, NULL, 'active', v_now
    );
    INSERT INTO public.access_tokens (
        id, user_id, label, token_digest, status, expires_at,
        created_at, last_used_at, revoked_at
    ) VALUES (
        v_token_id, v_user_id, 'public-register', p_token_digest, 'active',
        v_expires_at, v_now, NULL, NULL
    );
    UPDATE public.email_verification_codes AS codes
    SET used_at = v_now WHERE codes.id = v_code_id AND codes.used_at IS NULL;
    UPDATE public.email_verification_codes AS codes
    SET user_id = v_user_id WHERE pg_catalog.lower(codes.email) = v_email;
    INSERT INTO public.audit_events (
        id, actor_user_id, action, outcome, resource_type, resource_id,
        request_id, details, created_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text, v_user_id, 'identity.register',
        'succeeded', 'user', v_user_id, p_request_id,
        pg_catalog.jsonb_build_object(
            'course_id', v_course_id,
            'email_domain', pg_catalog.split_part(v_email, '@', 2)
        ), v_now
    );
    RETURN QUERY SELECT 'ok'::text, v_user_id, v_course_id, v_token_id,
        v_expires_at, pg_catalog.jsonb_build_array('student');
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.lookup_login(p_email text)
RETURNS TABLE(result_code text, user_id text, password_hash text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_email text := pg_catalog.lower(pg_catalog.btrim(p_email));
BEGIN
    IF pg_catalog.length(v_email) NOT BETWEEN 3 AND 255 THEN
        RETURN QUERY SELECT 'not_found'::text, NULL::text, NULL::text;
        RETURN;
    END IF;
    RETURN QUERY
    SELECT 'ok'::text, users.id::text, users.password_hash::text
    FROM public.users AS users
    WHERE pg_catalog.lower(users.email) = v_email
      AND users.status = 'active'
      AND users.deleted_at IS NULL
      AND users.password_hash IS NOT NULL
    LIMIT 1;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'not_found'::text, NULL::text, NULL::text;
    END IF;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.issue_login_token(
    p_email text,
    p_expected_password_hash text,
    p_token_digest text,
    p_token_ttl_hours smallint,
    p_request_id text
)
RETURNS TABLE(
    result_code text,
    user_id text,
    token_id text,
    expires_at timestamptz,
    roles jsonb
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_email text := pg_catalog.lower(pg_catalog.btrim(p_email));
    v_user_id text;
    v_password_hash text;
    v_token_id text;
    v_expires_at timestamptz;
    v_roles jsonb;
    v_now timestamptz := pg_catalog.clock_timestamp();
BEGIN
    IF pg_catalog.length(v_email) NOT BETWEEN 3 AND 255
       OR pg_catalog.length(p_expected_password_hash) NOT BETWEEN 1 AND 255
       OR p_token_digest !~ '^[0-9a-f]{64}$'
       OR p_token_ttl_hours NOT BETWEEN 1 AND 72
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_login_input_invalid';
    END IF;
    SELECT users.id INTO v_user_id
    FROM public.users AS users
    WHERE pg_catalog.lower(users.email) = v_email;
    IF v_user_id IS NULL THEN
        RETURN QUERY SELECT 'invalid_credentials'::text,
            NULL::text, NULL::text, NULL::timestamptz, NULL::jsonb;
        RETURN;
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:user:' || v_user_id, 0)
    );
    SELECT users.password_hash INTO v_password_hash
    FROM public.users AS users
    WHERE users.id = v_user_id
      AND users.status = 'active'
      AND users.deleted_at IS NULL
    FOR UPDATE;
    IF v_password_hash IS NULL OR v_password_hash <> p_expected_password_hash THEN
        RETURN QUERY SELECT 'invalid_credentials'::text,
            NULL::text, NULL::text, NULL::timestamptz, NULL::jsonb;
        RETURN;
    END IF;
    SELECT COALESCE(
        pg_catalog.jsonb_agg(role_rows.code ORDER BY role_rows.code),
        '[]'::jsonb
    ) INTO v_roles
    FROM public.user_roles AS assignments
    JOIN public.roles AS role_rows ON role_rows.id = assignments.role_id
    WHERE assignments.user_id = v_user_id;
    v_token_id := pg_catalog.gen_random_uuid()::text;
    v_expires_at := v_now + pg_catalog.make_interval(hours => p_token_ttl_hours);
    INSERT INTO public.access_tokens (
        id, user_id, label, token_digest, status, expires_at,
        created_at, last_used_at, revoked_at
    ) VALUES (
        v_token_id, v_user_id, 'public-login', p_token_digest, 'active',
        v_expires_at, v_now, NULL, NULL
    );
    INSERT INTO public.audit_events (
        id, actor_user_id, action, outcome, resource_type, resource_id,
        request_id, details, created_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text, v_user_id, 'identity.login',
        'succeeded', 'user', v_user_id, p_request_id,
        pg_catalog.jsonb_build_object(
            'email_domain', pg_catalog.split_part(v_email, '@', 2)
        ), v_now
    );
    RETURN QUERY SELECT 'ok'::text, v_user_id, v_token_id, v_expires_at, v_roles;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.authenticate_access_token(
    p_token_digest text,
    p_touch boolean
)
RETURNS TABLE(
    user_id text,
    access_token_id text,
    email text,
    assignments jsonb,
    expires_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_user_id text;
    v_token_id text;
    v_email text;
    v_assignments jsonb;
    v_expires_at timestamptz;
BEGIN
    IF p_token_digest !~ '^[0-9a-f]{64}$' THEN
        RETURN;
    END IF;
    SELECT tokens.user_id INTO v_user_id
    FROM public.access_tokens AS tokens WHERE tokens.token_digest = p_token_digest;
    IF v_user_id IS NULL THEN
        RETURN;
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:user:' || v_user_id, 0)
    );
    SELECT tokens.user_id, tokens.id, users.email, tokens.expires_at
    INTO v_user_id, v_token_id, v_email, v_expires_at
    FROM public.access_tokens AS tokens
    JOIN public.users AS users ON users.id = tokens.user_id
    WHERE tokens.token_digest = p_token_digest
      AND tokens.status = 'active'
      AND tokens.revoked_at IS NULL
      AND tokens.expires_at > pg_catalog.clock_timestamp()
      AND users.status = 'active'
      AND users.deleted_at IS NULL
    FOR UPDATE OF tokens;
    IF v_token_id IS NULL THEN
        RETURN;
    END IF;
    SELECT COALESCE(
        pg_catalog.jsonb_agg(
            pg_catalog.jsonb_build_object(
                'code', role_rows.code,
                'scope_type', role_assignments.scope_type,
                'scope_id', role_assignments.scope_id
            ) ORDER BY role_rows.code, role_assignments.scope_type,
                role_assignments.scope_id
        ), '[]'::jsonb
    ) INTO v_assignments
    FROM public.user_roles AS role_assignments
    JOIN public.roles AS role_rows ON role_rows.id = role_assignments.role_id
    WHERE role_assignments.user_id = v_user_id;
    IF p_touch THEN
        UPDATE public.access_tokens AS tokens
        SET last_used_at = pg_catalog.clock_timestamp()
        WHERE tokens.id = v_token_id;
    END IF;
    RETURN QUERY SELECT v_user_id, v_token_id, v_email,
        v_assignments, v_expires_at;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.lock_and_validate_token_subject(
    p_access_token_id text,
    p_user_id text
)
RETURNS TABLE(valid boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_valid boolean;
BEGIN
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:user:' || p_user_id, 0)
    );
    SELECT EXISTS (
        SELECT 1
        FROM public.access_tokens AS tokens
        JOIN public.users AS users ON users.id = tokens.user_id
        WHERE tokens.id = p_access_token_id
          AND tokens.user_id = p_user_id
          AND tokens.status = 'active'
          AND tokens.revoked_at IS NULL
          AND tokens.expires_at > pg_catalog.clock_timestamp()
          AND users.status = 'active'
          AND users.deleted_at IS NULL
        FOR UPDATE OF tokens, users
    ) INTO v_valid;
    RETURN QUERY SELECT COALESCE(v_valid, false);
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.logout_current(
    p_token_digest text,
    p_request_id text
)
RETURNS TABLE(result_code text, user_id text, token_id text, changed boolean)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_user_id text;
    v_token_id text;
    v_changed boolean := false;
    v_now timestamptz := pg_catalog.clock_timestamp();
BEGIN
    IF p_token_digest !~ '^[0-9a-f]{64}$'
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_logout_input_invalid';
    END IF;
    SELECT tokens.user_id, tokens.id INTO v_user_id, v_token_id
    FROM public.access_tokens AS tokens
    WHERE tokens.token_digest = p_token_digest;
    IF v_token_id IS NULL THEN
        RETURN QUERY SELECT 'token_invalid'::text,
            NULL::text, NULL::text, false;
        RETURN;
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:user:' || v_user_id, 0)
    );
    v_now := pg_catalog.clock_timestamp();
    SELECT tokens.user_id, tokens.id INTO v_user_id, v_token_id
    FROM public.access_tokens AS tokens
    JOIN public.users AS users ON users.id = tokens.user_id
    WHERE tokens.token_digest = p_token_digest
      AND users.status = 'active' AND users.deleted_at IS NULL
    FOR UPDATE OF tokens, users;
    IF v_token_id IS NULL THEN
        RETURN QUERY SELECT 'token_invalid'::text,
            NULL::text, NULL::text, false;
        RETURN;
    END IF;
    UPDATE public.access_tokens AS tokens
    SET status = 'revoked', revoked_at = v_now
    WHERE tokens.id = v_token_id
      AND tokens.status = 'active' AND tokens.revoked_at IS NULL;
    v_changed := FOUND;
    INSERT INTO public.audit_events (
        id, actor_user_id, action, outcome, resource_type, resource_id,
        request_id, details, created_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text, v_user_id, 'identity.logout',
        'succeeded', 'access_token', v_token_id, p_request_id,
        pg_catalog.jsonb_build_object('changed', v_changed), v_now
    );
    RETURN QUERY SELECT CASE WHEN v_changed THEN 'ok' ELSE 'no_change' END,
        v_user_id, v_token_id, v_changed;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.change_own_password(
    p_token_digest text,
    p_expected_password_hash text,
    p_new_password_hash text,
    p_request_id text
)
RETURNS TABLE(result_code text, user_id text, revoked_count integer)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_user_id text;
    v_current_hash text;
    v_revoked_count integer := 0;
    v_now timestamptz := pg_catalog.clock_timestamp();
BEGIN
    IF p_token_digest !~ '^[0-9a-f]{64}$'
       OR pg_catalog.length(p_expected_password_hash) NOT BETWEEN 1 AND 255
       OR p_new_password_hash !~ '^scrypt[$]131072[$]8[$]1[$][0-9a-f]{32}[$][0-9a-f]{64}$'
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_change_password_input_invalid';
    END IF;
    SELECT tokens.user_id INTO v_user_id
    FROM public.access_tokens AS tokens
    WHERE tokens.token_digest = p_token_digest;
    IF v_user_id IS NULL THEN
        RETURN QUERY SELECT 'token_invalid'::text, NULL::text, 0;
        RETURN;
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:user:' || v_user_id, 0)
    );
    v_now := pg_catalog.clock_timestamp();
    PERFORM tokens.id
    FROM public.access_tokens AS tokens
    WHERE tokens.token_digest = p_token_digest
      AND tokens.status = 'active'
      AND tokens.revoked_at IS NULL
      AND tokens.expires_at > v_now
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'token_invalid'::text, NULL::text, 0;
        RETURN;
    END IF;
    SELECT users.password_hash INTO v_current_hash
    FROM public.users AS users
    WHERE users.id = v_user_id
      AND users.status = 'active' AND users.deleted_at IS NULL
    FOR UPDATE;
    IF v_current_hash IS NULL OR v_current_hash <> p_expected_password_hash THEN
        RETURN QUERY SELECT 'invalid_credentials'::text, v_user_id, 0;
        RETURN;
    END IF;
    PERFORM tokens.id FROM public.access_tokens AS tokens
    WHERE tokens.user_id = v_user_id ORDER BY tokens.id FOR UPDATE;
    UPDATE public.users AS users SET password_hash = p_new_password_hash
    WHERE users.id = v_user_id;
    UPDATE public.access_tokens AS tokens
    SET status = 'revoked', revoked_at = v_now
    WHERE tokens.user_id = v_user_id
      AND tokens.status = 'active' AND tokens.revoked_at IS NULL;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;
    INSERT INTO public.audit_events (
        id, actor_user_id, action, outcome, resource_type, resource_id,
        request_id, details, created_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text, v_user_id,
        'identity.change_password', 'succeeded', 'user', v_user_id,
        p_request_id, '{}'::jsonb, v_now
    );
    RETURN QUERY SELECT 'ok'::text, v_user_id, v_revoked_count;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.reset_password(
    p_email text,
    p_code_digest text,
    p_new_password_hash text,
    p_request_id text
)
RETURNS TABLE(result_code text, user_id text, revoked_count integer)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_email text := pg_catalog.lower(pg_catalog.btrim(p_email));
    v_now timestamptz := pg_catalog.clock_timestamp();
    v_code_id text;
    v_user_id text;
    v_revoked_count integer := 0;
BEGIN
    IF pg_catalog.length(v_email) NOT BETWEEN 3 AND 255
       OR pg_catalog.strpos(v_email, '@') <= 1
       OR p_code_digest !~ '^[0-9a-f]{64}$'
       OR p_new_password_hash !~ '^scrypt[$]131072[$]8[$]1[$][0-9a-f]{32}[$][0-9a-f]{64}$'
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_password_reset_input_invalid';
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:password-reset:' || v_email, 0)
    );
    SELECT users.id INTO v_user_id FROM public.users AS users
    WHERE pg_catalog.lower(users.email) = v_email
      AND users.status = 'active' AND users.deleted_at IS NULL
      AND users.password_hash IS NOT NULL;
    IF v_user_id IS NULL THEN
        RETURN QUERY SELECT 'invalid_or_expired_code'::text, NULL::text, 0;
        RETURN;
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:user:' || v_user_id, 0)
    );
    v_now := pg_catalog.clock_timestamp();
    SELECT codes.id INTO v_code_id
    FROM public.email_verification_codes AS codes
    WHERE pg_catalog.lower(codes.email) = v_email
      AND codes.purpose = 'password_reset'
      AND codes.delivery_status = 'sent' AND codes.used_at IS NULL
      AND codes.expires_at > v_now AND codes.code_digest = p_code_digest
    ORDER BY codes.created_at DESC LIMIT 1 FOR UPDATE;
    IF v_code_id IS NULL THEN
        RETURN QUERY SELECT 'invalid_or_expired_code'::text, NULL::text, 0;
        RETURN;
    END IF;
    SELECT users.id INTO v_user_id
    FROM public.users AS users
    WHERE pg_catalog.lower(users.email) = v_email
      AND users.status = 'active' AND users.deleted_at IS NULL
      AND users.password_hash IS NOT NULL FOR UPDATE;
    IF v_user_id IS NULL THEN
        RETURN QUERY SELECT 'invalid_or_expired_code'::text, NULL::text, 0;
        RETURN;
    END IF;
    PERFORM tokens.id FROM public.access_tokens AS tokens
    WHERE tokens.user_id = v_user_id ORDER BY tokens.id FOR UPDATE;
    UPDATE public.users AS users SET password_hash = p_new_password_hash
    WHERE users.id = v_user_id;
    UPDATE public.email_verification_codes AS codes
    SET used_at = v_now WHERE codes.id = v_code_id AND codes.used_at IS NULL;
    UPDATE public.access_tokens AS tokens
    SET status = 'revoked', revoked_at = v_now
    WHERE tokens.user_id = v_user_id
      AND tokens.status = 'active' AND tokens.revoked_at IS NULL;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;
    INSERT INTO public.audit_events (
        id, actor_user_id, action, outcome, resource_type, resource_id,
        request_id, details, created_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text, v_user_id,
        'identity.password_reset', 'succeeded', 'user', v_user_id,
        p_request_id, '{}'::jsonb, v_now
    );
    RETURN QUERY SELECT 'ok'::text, v_user_id, v_revoked_count;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.revoke_authenticated_subject_tokens(
    p_token_digest text,
    p_reason_code text,
    p_request_id text
)
RETURNS TABLE(result_code text, user_id text, revoked_count integer)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_user_id text;
    v_revoked_count integer := 0;
    v_now timestamptz := pg_catalog.clock_timestamp();
BEGIN
    IF p_token_digest !~ '^[0-9a-f]{64}$'
       OR p_reason_code !~ '^[a-z0-9_-]{3,80}$'
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_revoke_input_invalid';
    END IF;
    SELECT tokens.user_id INTO v_user_id
    FROM public.access_tokens AS tokens
    WHERE tokens.token_digest = p_token_digest;
    IF v_user_id IS NULL THEN
        RETURN QUERY SELECT 'token_invalid'::text, NULL::text, 0;
        RETURN;
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:user:' || v_user_id, 0)
    );
    v_now := pg_catalog.clock_timestamp();
    PERFORM tokens.id FROM public.access_tokens AS tokens
    JOIN public.users AS users ON users.id = tokens.user_id
    WHERE tokens.token_digest = p_token_digest
      AND tokens.status = 'active'
      AND tokens.revoked_at IS NULL
      AND tokens.expires_at > v_now
      AND users.status = 'active' AND users.deleted_at IS NULL
    FOR UPDATE OF tokens, users;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'token_invalid'::text, NULL::text, 0;
        RETURN;
    END IF;
    PERFORM tokens.id FROM public.access_tokens AS tokens
    WHERE tokens.user_id = v_user_id ORDER BY tokens.id FOR UPDATE;
    UPDATE public.access_tokens AS tokens
    SET status = 'revoked', revoked_at = v_now
    WHERE tokens.user_id = v_user_id
      AND tokens.status = 'active' AND tokens.revoked_at IS NULL;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;
    INSERT INTO public.audit_events (
        id, actor_user_id, action, outcome, resource_type, resource_id,
        request_id, details, created_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text, v_user_id,
        'identity.tokens_revoked', 'succeeded', 'user', v_user_id,
        p_request_id,
        pg_catalog.jsonb_build_object('reason_code', p_reason_code), v_now
    );
    RETURN QUERY SELECT 'ok'::text, v_user_id, v_revoked_count;
END
$function$;

CREATE OR REPLACE FUNCTION identity_api.grant_role_as_admin(
    p_actor_token_digest text,
    p_target_email text,
    p_role_code text,
    p_scope_type text,
    p_scope_id text,
    p_request_id text
)
RETURNS TABLE(
    result_code text,
    target_user_id text,
    role_code text,
    scope_type text,
    scope_id text,
    created boolean
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog
AS $function$
DECLARE
    v_actor_user_id text;
    v_target_user_id text;
    v_role_id text;
    v_course_id text;
    v_assignment_id text;
    v_now timestamptz := pg_catalog.clock_timestamp();
BEGIN
    IF p_actor_token_digest !~ '^[0-9a-f]{64}$'
       OR pg_catalog.length(p_target_email) NOT BETWEEN 3 AND 255
       OR p_role_code NOT IN ('teacher', 'admin')
       OR p_scope_type NOT IN ('course', 'system')
       OR pg_catalog.length(p_request_id) NOT BETWEEN 1 AND 36 THEN
        RAISE EXCEPTION 'identity_grant_input_invalid';
    END IF;
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('identity:grant-role', 0)
    );
    SELECT tokens.user_id INTO v_actor_user_id
    FROM public.access_tokens AS tokens
    JOIN public.users AS users ON users.id = tokens.user_id
    WHERE tokens.token_digest = p_actor_token_digest
      AND tokens.status = 'active' AND tokens.revoked_at IS NULL
      AND tokens.expires_at > v_now
      AND users.status = 'active' AND users.deleted_at IS NULL
    FOR UPDATE OF tokens, users;
    IF v_actor_user_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM public.user_roles AS assignments
        JOIN public.roles AS role_rows ON role_rows.id = assignments.role_id
        WHERE assignments.user_id = v_actor_user_id
          AND role_rows.code = 'admin'
          AND assignments.scope_type = 'system'
          AND assignments.scope_id IS NULL
    ) THEN
        RETURN QUERY SELECT 'token_invalid'::text,
            NULL::text, NULL::text, NULL::text, NULL::text, false;
        RETURN;
    END IF;
    SELECT users.id INTO v_target_user_id
    FROM public.users AS users
    WHERE pg_catalog.lower(users.email) = pg_catalog.lower(pg_catalog.btrim(p_target_email))
      AND users.status = 'active' AND users.deleted_at IS NULL
    FOR UPDATE;
    IF v_target_user_id IS NULL THEN
        RETURN QUERY SELECT 'not_found'::text,
            NULL::text, NULL::text, NULL::text, NULL::text, false;
        RETURN;
    END IF;
    IF v_target_user_id = v_actor_user_id
       OR (p_role_code = 'admin' AND (p_scope_type <> 'system' OR p_scope_id IS NOT NULL))
       OR (p_role_code = 'teacher' AND (p_scope_type <> 'course' OR p_scope_id IS NULL)) THEN
        RETURN QUERY SELECT 'role_scope_invalid'::text,
            v_target_user_id, p_role_code, p_scope_type, p_scope_id, false;
        RETURN;
    END IF;
    SELECT role_rows.id INTO v_role_id FROM public.roles AS role_rows
    WHERE role_rows.code = p_role_code;
    IF v_role_id IS NULL THEN
        RAISE EXCEPTION 'identity_role_seed_missing';
    END IF;
    IF p_role_code = 'teacher' THEN
        SELECT courses.id INTO v_course_id FROM public.courses AS courses
        WHERE courses.id = p_scope_id AND courses.status = 'active';
        IF v_course_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM public.enrollments AS enrollments
            WHERE enrollments.user_id = v_target_user_id
              AND enrollments.course_id = v_course_id
              AND enrollments.status = 'active'
        ) THEN
            RETURN QUERY SELECT 'role_scope_invalid'::text,
                v_target_user_id, p_role_code, p_scope_type, p_scope_id, false;
            RETURN;
        END IF;
    ELSE
        v_course_id := NULL;
    END IF;
    SELECT assignments.id INTO v_assignment_id
    FROM public.user_roles AS assignments
    WHERE assignments.user_id = v_target_user_id
      AND assignments.role_id = v_role_id
      AND assignments.scope_type = p_scope_type
      AND assignments.scope_id IS NOT DISTINCT FROM v_course_id;
    IF v_assignment_id IS NOT NULL THEN
        RETURN QUERY SELECT 'no_change'::text,
            v_target_user_id, p_role_code, p_scope_type, v_course_id, false;
        RETURN;
    END IF;
    v_assignment_id := pg_catalog.gen_random_uuid()::text;
    INSERT INTO public.user_roles (id, user_id, role_id, scope_type, scope_id)
    VALUES (
        v_assignment_id, v_target_user_id, v_role_id, p_scope_type, v_course_id
    );
    INSERT INTO public.audit_events (
        id, actor_user_id, action, outcome, resource_type, resource_id,
        request_id, details, created_at
    ) VALUES (
        pg_catalog.gen_random_uuid()::text, v_actor_user_id,
        'identity.role_granted', 'succeeded', 'user_role', v_assignment_id,
        p_request_id,
        pg_catalog.jsonb_build_object(
            'target_user_id', v_target_user_id,
            'role', p_role_code,
            'scope_type', p_scope_type,
            'scope_id', v_course_id
        ), v_now
    );
    RETURN QUERY SELECT 'ok'::text,
        v_target_user_id, p_role_code, p_scope_type, v_course_id, true;
END
$function$;

ALTER FUNCTION identity_api.hit_auth_rate_limit(text, text, smallint)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.prepare_registration_code(text, text, smallint, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.prepare_password_reset_code(text, text, smallint, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.finalize_registration_code_delivery(text, text, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.register_student(text, text, text, text, text, smallint, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.lookup_login(text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.issue_login_token(text, text, text, smallint, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.authenticate_access_token(text, boolean)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.lock_and_validate_token_subject(text, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.logout_current(text, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.change_own_password(text, text, text, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.reset_password(text, text, text, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.revoke_authenticated_subject_tokens(text, text, text)
    OWNER TO os_agent_identity_owner;
ALTER FUNCTION identity_api.grant_role_as_admin(text, text, text, text, text, text)
    OWNER TO os_agent_identity_owner;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA identity_api FROM PUBLIC,
    os_agent_identity, os_agent_runtime;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA identity_api TO os_agent_identity;
GRANT EXECUTE ON FUNCTION
    identity_api.authenticate_access_token(text, boolean),
    identity_api.lock_and_validate_token_subject(text, text),
    identity_api.revoke_authenticated_subject_tokens(text, text, text)
TO os_agent_runtime;

-- The public runtime no longer owns identity mutation or secret-bearing reads.
REVOKE ALL ON public.email_verification_codes FROM os_agent_runtime;
REVOKE ALL ON public.users FROM os_agent_runtime;
REVOKE ALL ON public.access_tokens FROM os_agent_runtime;
REVOKE INSERT, UPDATE, DELETE ON public.roles, public.user_roles,
    public.enrollments FROM os_agent_runtime;
GRANT SELECT (id, external_subject, display_name, status, created_at, deleted_at)
    ON public.users TO os_agent_runtime;
GRANT SELECT ON public.roles, public.user_roles, public.enrollments
    TO os_agent_runtime;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM os_agent_identity;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM os_agent_identity;
