\set ON_ERROR_STOP on

-- Run as a PostgreSQL cluster role administrator (CREATEROLE) that also owns,
-- or can grant on, every public object after Alembic migrations. A plain
-- database owner without CREATEROLE is insufficient. These login
-- roles are created without passwords and therefore cannot authenticate under
-- the required SCRAM host policy until an operator sets each password through
-- a secret-safe interactive channel. Never place passwords in this file/argv.
-- The combined content boundary additionally resets definer ownership and
-- memberships: use the approved cluster superuser and a single transaction.
DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_runtime') THEN
        CREATE ROLE os_agent_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_release') THEN
        CREATE ROLE os_agent_release LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_release_transition_owner') THEN
        CREATE ROLE os_agent_release_transition_owner NOLOGIN NOSUPERUSER NOCREATEDB
            NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_release_prepare') THEN
        CREATE ROLE os_agent_release_prepare LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_provision') THEN
        CREATE ROLE os_agent_provision LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_content') THEN
        CREATE ROLE os_agent_content LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_privacy') THEN
        CREATE ROLE os_agent_privacy LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_backup') THEN
        CREATE ROLE os_agent_backup LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_maintenance') THEN
        CREATE ROLE os_agent_maintenance LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_identity_owner') THEN
        CREATE ROLE os_agent_identity_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'os_agent_identity') THEN
        CREATE ROLE os_agent_identity LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION;
    END IF;
END
$roles$;

ALTER ROLE os_agent_runtime NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_release NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_release_transition_owner NOLOGIN NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_release_prepare LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_provision NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_content NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_privacy NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_backup NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_maintenance NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_identity_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE os_agent_identity LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT
    NOREPLICATION NOBYPASSRLS;

DO $memberships$
DECLARE
    membership record;
BEGIN
    FOR membership IN
        SELECT parent.rolname AS parent_name, child.rolname AS child_name
        FROM pg_auth_members member
        JOIN pg_roles parent ON parent.oid = member.roleid
        JOIN pg_roles child ON child.oid = member.member
        WHERE child.rolname IN (
            'os_agent_runtime', 'os_agent_release', 'os_agent_provision',
            'os_agent_release_prepare', 'os_agent_release_transition_owner',
            'os_agent_content', 'os_agent_privacy', 'os_agent_backup',
            'os_agent_maintenance', 'os_agent_identity_owner',
            'os_agent_identity', 'os_agent_release_prepare',
            'os_agent_release_transition_owner'
        )
        OR parent.rolname IN (
            'os_agent_runtime', 'os_agent_release', 'os_agent_provision',
            'os_agent_release_prepare', 'os_agent_release_transition_owner',
            'os_agent_content', 'os_agent_privacy', 'os_agent_backup',
            'os_agent_maintenance', 'os_agent_identity_owner',
            'os_agent_identity'
        )
    LOOP
        EXECUTE format(
            'REVOKE %I FROM %I',
            membership.parent_name,
            membership.child_name
        );
    END LOOP;
END
$memberships$;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM
    os_agent_runtime,
    os_agent_release,
    os_agent_release_prepare,
    os_agent_release_transition_owner,
    os_agent_provision,
    os_agent_content,
    os_agent_privacy,
    os_agent_backup,
    os_agent_maintenance,
    os_agent_identity_owner,
    os_agent_identity;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM
    os_agent_runtime,
    os_agent_release,
    os_agent_release_prepare,
    os_agent_release_transition_owner,
    os_agent_provision,
    os_agent_content,
    os_agent_privacy,
    os_agent_backup,
    os_agent_maintenance,
    os_agent_identity_owner,
    os_agent_identity;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM
    PUBLIC,
    os_agent_runtime,
    os_agent_release,
    os_agent_release_prepare,
    os_agent_release_transition_owner,
    os_agent_provision,
    os_agent_content,
    os_agent_privacy,
    os_agent_backup,
    os_agent_maintenance,
    os_agent_identity_owner,
    os_agent_identity;
SELECT format(
    'GRANT CONNECT ON DATABASE %I TO os_agent_runtime, os_agent_release, '
    'os_agent_release_prepare, os_agent_provision, os_agent_content, os_agent_privacy, os_agent_backup, '
    'os_agent_maintenance, os_agent_identity',
    current_database()
)
\gexec
GRANT USAGE ON SCHEMA public TO
    os_agent_runtime,
    os_agent_release,
    os_agent_provision,
    os_agent_content,
    os_agent_privacy,
    os_agent_backup,
    os_agent_maintenance,
    os_agent_identity_owner,
    os_agent_identity;

CREATE OR REPLACE FUNCTION public.os_agent_guard_release_transition()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $guard$
BEGIN
    IF NEW.status = 'published'
       AND OLD.status IS DISTINCT FROM 'published'
       AND current_user <> 'os_agent_release' THEN
        RAISE EXCEPTION 'published transition requires os_agent_release';
    END IF;
    IF OLD.status = 'published'
       AND NEW.status IS DISTINCT FROM 'published'
       AND current_user <> 'os_agent_release' THEN
        RAISE EXCEPTION 'published rollback requires os_agent_release';
    END IF;
    RETURN NEW;
END
$guard$;
REVOKE ALL ON FUNCTION public.os_agent_guard_release_transition() FROM PUBLIC;
DROP TRIGGER IF EXISTS os_agent_release_transition_guard ON content_versions;
CREATE TRIGGER os_agent_release_transition_guard
BEFORE UPDATE OF status ON content_versions
FOR EACH ROW
EXECUTE FUNCTION public.os_agent_guard_release_transition();

CREATE OR REPLACE FUNCTION public.os_agent_guard_content_version_authoring()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $content_version_guard$
BEGIN
    IF current_user <> 'os_agent_content' THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'staging' THEN
            RAISE EXCEPTION 'content role may insert staging versions only';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status <> 'staging' THEN
        RAISE EXCEPTION 'approved or published content version is immutable';
    END IF;
    IF NEW.status NOT IN ('staging', 'approved') THEN
        RAISE EXCEPTION 'content role cannot publish a content version';
    END IF;
    RETURN NEW;
END
$content_version_guard$;
REVOKE ALL ON FUNCTION public.os_agent_guard_content_version_authoring()
FROM PUBLIC;
DROP TRIGGER IF EXISTS os_agent_content_version_authoring_guard
ON content_versions;
CREATE TRIGGER os_agent_content_version_authoring_guard
BEFORE INSERT OR UPDATE ON content_versions
FOR EACH ROW
EXECUTE FUNCTION public.os_agent_guard_content_version_authoring();

CREATE OR REPLACE FUNCTION public.os_agent_guard_authored_content()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $authored_guard$
DECLARE
    old_version_status text;
    new_version_status text;
BEGIN
    IF current_user <> 'os_agent_content' THEN
        RETURN coalesce(NEW, OLD);
    END IF;
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        SELECT status INTO old_version_status
        FROM public.content_versions
        WHERE id = OLD.content_version_id;
        IF old_version_status IS DISTINCT FROM 'staging' THEN
            RAISE EXCEPTION 'existing authored row is not staging';
        END IF;
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        SELECT status INTO new_version_status
        FROM public.content_versions
        WHERE id = NEW.content_version_id;
        IF new_version_status IS DISTINCT FROM 'staging' THEN
            RAISE EXCEPTION 'target authored row is not staging';
        END IF;
    END IF;
    RETURN coalesce(NEW, OLD);
END
$authored_guard$;
REVOKE ALL ON FUNCTION public.os_agent_guard_authored_content() FROM PUBLIC;

DO $authored_triggers$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'content_assets', 'content_staging_rows', 'knowledge_points',
        'knowledge_relations', 'layered_contents', 'questions',
        'question_governance', 'rubrics', 'learning_stages',
        'learning_stage_knowledge_points', 'stage_blueprints',
        'remediation_routes', 'teaching_content_blocks'
    ]
    LOOP
        EXECUTE format(
            'DROP TRIGGER IF EXISTS os_agent_authored_content_guard ON %I',
            table_name
        );
        EXECUTE format(
            'CREATE TRIGGER os_agent_authored_content_guard '
            'BEFORE INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW '
            'EXECUTE FUNCTION public.os_agent_guard_authored_content()',
            table_name
        );
    END LOOP;
END
$authored_triggers$;

CREATE OR REPLACE FUNCTION public.os_agent_guard_question_link()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $question_link_guard$
DECLARE
    old_version_status text;
    new_version_status text;
BEGIN
    IF current_user <> 'os_agent_content' THEN
        RETURN coalesce(NEW, OLD);
    END IF;
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        SELECT version.status INTO old_version_status
        FROM public.questions question
        JOIN public.content_versions version
          ON version.id = question.content_version_id
        WHERE question.id = OLD.question_id;
        IF old_version_status IS DISTINCT FROM 'staging' THEN
            RAISE EXCEPTION 'existing question link is not staging';
        END IF;
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        SELECT version.status INTO new_version_status
        FROM public.questions question
        JOIN public.content_versions version
          ON version.id = question.content_version_id
        WHERE question.id = NEW.question_id;
        IF new_version_status IS DISTINCT FROM 'staging' THEN
            RAISE EXCEPTION 'target question link is not staging';
        END IF;
    END IF;
    RETURN coalesce(NEW, OLD);
END
$question_link_guard$;
REVOKE ALL ON FUNCTION public.os_agent_guard_question_link() FROM PUBLIC;
DROP TRIGGER IF EXISTS os_agent_question_link_guard
ON question_knowledge_points;
CREATE TRIGGER os_agent_question_link_guard
BEFORE INSERT OR UPDATE OR DELETE ON question_knowledge_points
FOR EACH ROW
EXECUTE FUNCTION public.os_agent_guard_question_link();

-- API runtime: content and identity reference data are read-only. The process
-- can write only authentication use, consent, audit, AI, rate and learning data.
GRANT SELECT ON
    alembic_version, roles, user_roles, courses, enrollments,
    content_versions, content_assets, content_staging_rows,
    course_path_content_bindings, teaching_content_blocks,
    knowledge_points, knowledge_relations, layered_contents,
    questions, question_governance, question_knowledge_points, rubrics,
    learning_stages, learning_stage_knowledge_points, stage_blueprints,
    remediation_routes,
    pilot_consent_events, data_deletion_requests,
    ai_interactions, ai_citations,
    learning_paths, learning_sessions, learning_events, mastery_states,
    mastery_inheritance_records, mastery_inheritance_reviews,
    mastery_inheritance_review_dispositions,
    mastery_inheritance_recheck_assignment_runs,
    mastery_inheritance_recheck_assignments,
    question_attempts, stage_attempts, wrong_book_entries,
    recommendations, review_schedules, rate_limit_windows
TO os_agent_runtime;
GRANT SELECT (id, external_subject, display_name, status, created_at, deleted_at)
ON users TO os_agent_runtime;
-- Practice metrics exclude any QA-authorized student without exposing the
-- signed delta, counters, expiry, status, or granting QA-authoring authority.
GRANT SELECT (id, user_id, course_id)
ON content_review_qa_authorizations TO os_agent_runtime;
GRANT INSERT ON audit_events TO os_agent_runtime;
GRANT SELECT, INSERT ON pilot_consent_events, data_deletion_requests
TO os_agent_runtime;
GRANT INSERT ON ai_interactions, ai_citations TO os_agent_runtime;
GRANT SELECT, INSERT ON exam_practice_attempts, exam_practice_draft_revisions,
    exam_practice_submissions, exam_practice_review_items TO os_agent_runtime;
GRANT UPDATE (answer_drafts, revision, status, last_submission_id, updated_at)
    ON exam_practice_attempts TO os_agent_runtime;
GRANT UPDATE (reference_viewed, ai_assisted, self_reviews)
    ON exam_practice_submissions TO os_agent_runtime;
GRANT UPDATE (status, reason) ON exam_practice_review_items TO os_agent_runtime;
GRANT UPDATE (
    provider, model_name, output_text, structured_output,
    processing_status, result_type, attempt_count, processing_started_at,
    provider_request_ids, no_hit, review_status, error_code, updated_at
) ON ai_interactions TO os_agent_runtime;
GRANT INSERT ON
    learning_paths, learning_sessions, learning_events, mastery_states,
    question_attempts, stage_attempts, wrong_book_entries,
    recommendations, review_schedules, rate_limit_windows
TO os_agent_runtime;
GRANT INSERT ON mastery_inheritance_reviews, mastery_inheritance_review_dispositions,
    mastery_inheritance_recheck_assignment_runs,
    mastery_inheritance_recheck_assignments
TO os_agent_runtime;
GRANT UPDATE (
    status, completed_at, completion_attempt_id, cancelled_at,
    cancellation_reason_code
)
ON mastery_inheritance_recheck_assignments TO os_agent_runtime;
GRANT UPDATE (
    target, ordered_stage_source_ids, current_stage_source_id,
    current_knowledge_point_source_id, last_position, updated_at
) ON learning_paths TO os_agent_runtime;
GRANT UPDATE (payload) ON learning_events TO os_agent_runtime;
GRANT UPDATE (
    current_chapter, last_position, status, ended_at
) ON learning_sessions TO os_agent_runtime;
GRANT UPDATE (
    mastery, evidence_count, algorithm_version, last_attempt_id, updated_at
) ON mastery_states TO os_agent_runtime;
GRANT UPDATE (result_snapshot) ON question_attempts TO os_agent_runtime;
GRANT UPDATE (
    score, core_score, passed, weak_knowledge_point_source_ids,
    evaluation_version, completed_at
) ON stage_attempts TO os_agent_runtime;
GRANT UPDATE (
    knowledge_point_source_ids, error_count, last_attempt_id,
    last_error_reason, status, updated_at
) ON wrong_book_entries TO os_agent_runtime;
GRANT UPDATE (status) ON recommendations TO os_agent_runtime;
GRANT UPDATE (
    due_at, interval_days, ease_factor, status, algorithm_version
) ON review_schedules TO os_agent_runtime;
GRANT UPDATE (request_count) ON rate_limit_windows TO os_agent_runtime;

CREATE OR REPLACE FUNCTION public.os_agent_guard_path_release_binding()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $path_release_guard$
DECLARE
    target_status text;
    target_validation text;
    target_teacher_approved boolean;
    target_origin_kind text;
    target_origin_path text;
    target_origin_scope text;
    target_rights_status text;
    target_course_status text;
    publisher_is_admin boolean;
BEGIN
    IF current_user = 'os_agent_release_transition_owner' THEN
        IF TG_OP = 'UPDATE' THEN
            IF NEW.course_id IS DISTINCT FROM OLD.course_id
               OR NEW.path_type IS DISTINCT FROM OLD.path_type
               OR NEW.content_version_id IS DISTINCT FROM OLD.content_version_id
               OR (
                   OLD.status = 'active' AND NEW.status = 'retired'
                   AND NEW.bound_at IS DISTINCT FROM OLD.bound_at
               )
               OR (
                   OLD.status = 'draft' AND NEW.status = 'active'
                   AND NEW.bound_at IS NULL
               )
               OR NOT (
                   (OLD.status = 'active' AND NEW.status = 'retired')
                   OR (OLD.status = 'draft' AND NEW.status IN ('active', 'retired'))
               ) THEN
                RAISE EXCEPTION 'transition owner may only perform prepared path transitions';
            END IF;
            RETURN NEW;
        END IF;
        IF NEW.path_type NOT IN ('course_current', 'exam_408') OR NEW.status <> 'active' THEN
            RAISE EXCEPTION 'transition owner may only insert active prepared path bindings';
        END IF;
        RETURN NEW;
    END IF;
    IF current_user = 'os_agent_content' THEN
        IF TG_OP = 'UPDATE' THEN
            IF OLD.status <> 'draft'
               OR NEW.status <> 'retired'
               OR NEW.course_id IS DISTINCT FROM OLD.course_id
               OR NEW.path_type IS DISTINCT FROM OLD.path_type
               OR NEW.content_version_id IS DISTINCT FROM OLD.content_version_id
               OR NEW.bound_at IS DISTINCT FROM OLD.bound_at
               OR NEW.bound_by_user_id IS DISTINCT FROM OLD.bound_by_user_id THEN
                RAISE EXCEPTION 'content role may only retire a draft path binding';
            END IF;
            RETURN NEW;
        END IF;
        IF NEW.path_type <> 'exam_408' OR NEW.status <> 'draft' THEN
            RAISE EXCEPTION 'content role may insert exam_408 draft bindings only';
        END IF;
        SELECT status, validation_status, teacher_approved,
               validation_report #>> '{content_origin,kind}',
               validation_report #>> '{content_origin,course_path}',
               validation_report #>> '{content_origin,scope}',
               validation_report #>> '{content_origin,rights_status}'
        INTO target_status, target_validation, target_teacher_approved,
             target_origin_kind, target_origin_path, target_origin_scope,
             target_rights_status
        FROM public.content_versions
        WHERE id = NEW.content_version_id;
        SELECT status INTO target_course_status
        FROM public.courses
        WHERE id = NEW.course_id;
        SELECT EXISTS (
            SELECT 1
            FROM public.users AS actor
            JOIN public.user_roles AS actor_role
              ON actor_role.user_id = actor.id
            JOIN public.roles AS role
              ON role.id = actor_role.role_id
            WHERE actor.id = NEW.bound_by_user_id
              AND actor.status = 'active'
              AND role.code = 'admin'
              AND actor_role.scope_type = 'system'
              AND actor_role.scope_id IS NULL
        ) INTO publisher_is_admin;
        IF target_status NOT IN ('staging', 'approved')
           OR target_validation IS DISTINCT FROM 'ready'
           OR target_teacher_approved IS DISTINCT FROM FALSE
           OR target_origin_kind IS DISTINCT FROM 'original'
           OR target_origin_path IS DISTINCT FROM 'exam_408'
           OR target_origin_scope IS DISTINCT FROM 'process_threads_pilot'
           OR target_rights_status IS DISTINCT FROM 'owned'
           OR target_course_status IS DISTINCT FROM 'active'
           OR publisher_is_admin IS DISTINCT FROM TRUE THEN
            RAISE EXCEPTION 'teacher-review draft binding prerequisites are not satisfied';
        END IF;
        RETURN NEW;
    END IF;
    IF current_user <> 'os_agent_release' THEN
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.status <> 'active'
           OR NEW.status <> 'retired'
           OR NEW.course_id IS DISTINCT FROM OLD.course_id
           OR NEW.path_type IS DISTINCT FROM OLD.path_type
           OR NEW.content_version_id IS DISTINCT FROM OLD.content_version_id
           OR NEW.bound_at IS DISTINCT FROM OLD.bound_at
           OR NEW.bound_by_user_id IS DISTINCT FROM OLD.bound_by_user_id THEN
            RAISE EXCEPTION 'release role may only retire an active path binding';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.path_type <> 'exam_408' OR NEW.status <> 'active' THEN
        RAISE EXCEPTION 'release role may insert active exam_408 bindings only';
    END IF;
    SELECT status, validation_status, teacher_approved
    INTO target_status, target_validation, target_teacher_approved
    FROM public.content_versions
    WHERE id = NEW.content_version_id;
    SELECT status INTO target_course_status
    FROM public.courses
    WHERE id = NEW.course_id;
    SELECT EXISTS (
        SELECT 1
        FROM public.users AS actor
        JOIN public.user_roles AS actor_role
          ON actor_role.user_id = actor.id
        JOIN public.roles AS role
          ON role.id = actor_role.role_id
        WHERE actor.id = NEW.bound_by_user_id
          AND actor.status = 'active'
          AND role.code = 'admin'
          AND actor_role.scope_type = 'system'
          AND actor_role.scope_id IS NULL
    ) INTO publisher_is_admin;
    IF target_status IS DISTINCT FROM 'published'
       OR target_validation IS DISTINCT FROM 'ready'
       OR target_teacher_approved IS DISTINCT FROM TRUE
       OR target_course_status IS DISTINCT FROM 'active'
       OR publisher_is_admin IS DISTINCT FROM TRUE THEN
        RAISE EXCEPTION 'path binding release prerequisites are not satisfied';
    END IF;
    RETURN NEW;
END
$path_release_guard$;
REVOKE ALL ON FUNCTION public.os_agent_guard_path_release_binding() FROM PUBLIC;
DROP TRIGGER IF EXISTS os_agent_path_release_binding_guard
ON course_path_content_bindings;
CREATE TRIGGER os_agent_path_release_binding_guard
BEFORE INSERT OR UPDATE ON course_path_content_bindings
FOR EACH ROW
EXECUTE FUNCTION public.os_agent_guard_path_release_binding();

-- Review-only release identity.  Until the prepared-transition definer API is
-- deployed, the role is deliberately read-only: every mutation command fails
-- closed in the CLI and direct SQL has no lifecycle/binding/audit DML.
GRANT SELECT ON
    roles, user_roles, courses, enrollments, content_versions,
    course_path_content_bindings,
    knowledge_points, knowledge_point_version_mappings, mastery_states,
    mastery_inheritance_records, mastery_inheritance_runs,
    mastery_inheritance_reviews, mastery_inheritance_review_dispositions,
    mastery_inheritance_recheck_assignments, content_revision_handoff_bindings,
    content_revision_handoff_consumptions, release_consumptions
TO os_agent_release;
GRANT SELECT (id, external_subject, display_name, status, created_at, deleted_at)
ON users TO os_agent_release;
GRANT SELECT ON
    content_assets, content_staging_rows, knowledge_relations,
    layered_contents, teaching_content_blocks, questions,
    question_governance, question_knowledge_points, rubrics,
    learning_stages, learning_stage_knowledge_points, stage_blueprints,
    remediation_routes
TO os_agent_release;

-- Identity provisioning. It cannot read learning responses, publish content,
-- or execute participant data deletion.
GRANT SELECT ON users, roles, user_roles, courses, enrollments, access_tokens
TO os_agent_provision;
GRANT INSERT ON users, roles, user_roles, courses, enrollments, access_tokens
TO os_agent_provision;
GRANT UPDATE (status) ON users TO os_agent_provision;
GRANT UPDATE (status, revoked_at) ON access_tokens TO os_agent_provision;
GRANT INSERT ON audit_events TO os_agent_provision;

-- Privacy operator can see only identifiers/status needed to count and verify
-- erasure. It cannot read responses, AI output, or authored question content.
GRANT SELECT, UPDATE (
    user_id, status, completed_at, completion_evidence_ref,
    completion_evidence_sha256
) ON data_deletion_requests TO os_agent_privacy;
GRANT SELECT (id) ON users TO os_agent_privacy;
SELECT (pg_catalog.to_regclass('public.student_roster_entries') IS NOT NULL)
    AS has_student_roster \gset
\if :has_student_roster
GRANT SELECT (bound_user_id) ON student_roster_entries TO os_agent_privacy;
\endif
GRANT SELECT (user_id) ON
    access_tokens, enrollments, learning_events, learning_paths,
    learning_sessions, mastery_states, pilot_consent_events,
    question_attempts, recommendations, review_schedules, stage_attempts,
    user_roles, wrong_book_entries, ai_interactions,
    exam_practice_attempts, exam_practice_draft_revisions,
    exam_practice_submissions, exam_practice_review_items,
    email_verification_codes
TO os_agent_privacy;
GRANT SELECT (actor_user_id, resource_id, resource_type) ON audit_events
TO os_agent_privacy;
GRANT UPDATE (resource_id) ON audit_events TO os_agent_privacy;
GRANT SELECT (publisher_id) ON release_consumptions TO os_agent_privacy;
GRANT SELECT (subject_id) ON rate_limit_windows TO os_agent_privacy;
GRANT SELECT (created_by, published_by) ON content_versions
TO os_agent_privacy;
GRANT INSERT ON audit_events TO os_agent_privacy;

-- Staging/teacher approval can mutate authored content but has no release
-- receipt or system identity privilege. Publication remains the release role.
GRANT SELECT ON
    users, roles, user_roles, courses, content_versions, release_consumptions,
    mastery_inheritance_reviews, mastery_inheritance_review_dispositions,
    content_revision_handoff_bindings, course_path_content_bindings
TO os_agent_content;
GRANT SELECT, INSERT, UPDATE, DELETE ON
    content_assets, content_staging_rows, knowledge_points,
    knowledge_relations, layered_contents, questions, question_governance,
    question_knowledge_points, rubrics, learning_stages,
    learning_stage_knowledge_points, stage_blueprints, remediation_routes,
    teaching_content_blocks
TO os_agent_content;
GRANT INSERT ON content_versions TO os_agent_content;
GRANT UPDATE (
    label, workbook_sha256, assets_sha256, source_workbook, source_assets,
    validation_status, validation_report,
    materialization_sha256
) ON content_versions TO os_agent_content;
GRANT INSERT ON content_revision_handoff_bindings, audit_events
TO os_agent_content;
REVOKE INSERT, UPDATE, DELETE ON course_path_content_bindings FROM os_agent_content;
REVOKE UPDATE (status) ON course_path_content_bindings FROM os_agent_content;
REVOKE UPDATE (status, teacher_approved) ON content_versions FROM os_agent_content;

CREATE OR REPLACE FUNCTION public.os_agent_guard_content_revision_handoff_binding()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $handoff_binding_guard$
DECLARE
    candidate_status text;
    candidate_validation text;
    course_current text;
    review_course text;
    review_target text;
    disposition_course text;
    disposition_action text;
    disposition_review text;
    current_disposition text;
BEGIN
    IF current_user <> 'os_agent_content' THEN
        RETURN coalesce(NEW, OLD);
    END IF;
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        RAISE EXCEPTION 'content role cannot mutate existing handoff bindings';
    END IF;
    SELECT status, validation_status INTO candidate_status, candidate_validation
    FROM public.content_versions
    WHERE id = NEW.content_version_id;
    IF candidate_status IS DISTINCT FROM 'staging'
       OR candidate_validation IS DISTINCT FROM 'ready'
       OR NEW.content_version_id = NEW.revision_base_content_version_id THEN
        RAISE EXCEPTION 'handoff binding requires a distinct ready staging candidate';
    END IF;
    SELECT current_content_version_id INTO course_current
    FROM public.courses
    WHERE id = NEW.course_id;
    SELECT review.course_id, review.target_content_version_id,
           disposition.course_id, disposition.action, disposition.review_id
    INTO review_course, review_target, disposition_course, disposition_action,
         disposition_review
    FROM public.mastery_inheritance_review_dispositions AS disposition
    JOIN public.mastery_inheritance_reviews AS review
      ON review.id = disposition.review_id
    WHERE disposition.id = NEW.review_disposition_id;
    SELECT later.id INTO current_disposition
    FROM public.mastery_inheritance_review_dispositions AS later
    WHERE later.review_id = disposition_review
    ORDER BY later.decided_at DESC, later.id DESC
    LIMIT 1;
    IF course_current IS DISTINCT FROM NEW.revision_base_content_version_id
       OR review_course IS DISTINCT FROM NEW.course_id
       OR disposition_course IS DISTINCT FROM NEW.course_id
       OR review_target IS DISTINCT FROM NEW.revision_base_content_version_id
       OR disposition_action IS DISTINCT FROM 'content_revision'
       OR current_disposition IS DISTINCT FROM NEW.review_disposition_id THEN
        RAISE EXCEPTION 'handoff binding requires a current same-course content_revision';
    END IF;
    RETURN NEW;
END
$handoff_binding_guard$;
REVOKE ALL ON FUNCTION public.os_agent_guard_content_revision_handoff_binding()
FROM PUBLIC;
DROP TRIGGER IF EXISTS os_agent_content_revision_handoff_binding_guard
ON content_revision_handoff_bindings;
CREATE TRIGGER os_agent_content_revision_handoff_binding_guard
BEFORE INSERT OR UPDATE OR DELETE ON content_revision_handoff_bindings
FOR EACH ROW
EXECUTE FUNCTION public.os_agent_guard_content_revision_handoff_binding();

-- pg_dump reader: no DML, role/admin inspection, or release capability.
GRANT SELECT ON ALL TABLES IN SCHEMA public TO os_agent_backup;

-- Bounded retention worker: it can delete only rate windows and audit events.
-- Application data, content, identity, consent and release state are excluded.
GRANT SELECT (id, window_started_at), DELETE ON rate_limit_windows
TO os_agent_maintenance;
GRANT SELECT (id, action, created_at), DELETE ON audit_events
TO os_agent_maintenance;
GRANT INSERT ON audit_events TO os_agent_maintenance;

-- Future migrations must be followed by this grant contract again. The release
-- readiness audit treats any unexpected runtime privilege as a hard blocker.
\ir content-approval-boundary.sql
\ir content-materialization.sql
\ir course-current-release-boundary.sql
-- The reset above revokes the identity definer's underlying table grants too.
-- Restore its reviewed contract last; public runtime keeps only the narrow API.
\ir identity-boundary.sql
\if :has_student_roster
\ir ../../backend/migrations/sql/student-roster-boundary.sql
\endif
SELECT (pg_catalog.to_regclass('public.teacher_progress_cohort_grants') IS NOT NULL)
    AS has_teacher_progress_cohorts \gset
\if :has_teacher_progress_cohorts
\ir ../../backend/migrations/sql/teacher-progress-cohort-boundary.sql
\endif
SELECT (pg_catalog.to_regclass('public.teacher_disclosure_consents') IS NOT NULL)
    AS has_teacher_disclosure \gset
\if :has_teacher_disclosure
\ir ../../backend/migrations/sql/teacher-disclosure-boundary.sql
\endif
SELECT EXISTS (SELECT 1 FROM public.alembic_version WHERE version_num = 'b9d4e5f6a7c8')
    AS has_teacher_class_progress \gset
\if :has_teacher_class_progress
\ir ../../backend/migrations/sql/teacher-class-progress-boundary.sql
\endif
