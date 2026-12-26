REVOKE EXECUTE ON FUNCTION identity_api.teacher_cohort_roster_identities(text,text,text,text,text[],text,text)
    FROM PUBLIC, os_agent_runtime, os_agent_identity;
REVOKE ALL ON public.teacher_disclosure_consents FROM os_agent_runtime, os_agent_identity;
GRANT SELECT (teacher_id) ON public.teacher_progress_cohort_grants TO os_agent_privacy;

CREATE OR REPLACE FUNCTION identity_api.teacher_cohort_roster_identities(
    p_token text, p_teacher text, p_course text, p_cohort text,
    p_students text[]
) RETURNS TABLE(user_id text, student_number text, full_name text)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $function$
    SELECT e.user_id::text, r.student_number::text, r.full_name::text
    FROM public.enrollments e
    JOIN public.users u ON u.id = e.user_id
    LEFT JOIN public.student_roster_entries r
      ON r.bound_user_id = e.user_id AND r.course_id = e.course_id
    WHERE pg_catalog.cardinality(p_students) <= 100
      AND e.course_id = p_course AND e.user_id = ANY(p_students)
      AND e.status = 'active' AND e.cohort_code = p_cohort
      AND u.status = 'active' AND u.deleted_at IS NULL
      AND EXISTS (
          SELECT 1 FROM public.user_roles ur JOIN public.roles sr ON sr.id = ur.role_id
          WHERE ur.user_id = u.id AND sr.code = 'student'
            AND ((ur.scope_type = 'system' AND ur.scope_id IS NULL)
                 OR (ur.scope_type = 'course' AND ur.scope_id = p_course))
      )
      AND NOT EXISTS (SELECT 1 FROM public.data_deletion_requests d WHERE d.user_id = u.id
                      AND d.status IN ('pending', 'in_progress'))
      AND NOT EXISTS (
          SELECT 1 FROM public.pilot_consent_events pc
          WHERE pc.id = (SELECT latest.id FROM public.pilot_consent_events latest
                         WHERE latest.user_id = u.id
                         ORDER BY latest.occurred_at DESC, latest.id DESC LIMIT 1)
            AND pc.decision = 'withdrawn'
      )
      AND EXISTS (
          SELECT 1 FROM public.access_tokens t JOIN public.users teacher ON teacher.id = t.user_id
          JOIN public.user_roles ur ON ur.user_id = teacher.id
          JOIN public.roles role ON role.id = ur.role_id AND role.code = 'teacher'
          JOIN public.teacher_progress_cohort_grants g ON g.teacher_id = teacher.id
          WHERE t.id = p_token AND teacher.id = p_teacher AND t.status = 'active'
            AND t.revoked_at IS NULL AND t.expires_at > pg_catalog.clock_timestamp()
            AND teacher.status = 'active' AND teacher.deleted_at IS NULL
            AND g.course_id = p_course AND g.cohort_code = p_cohort
            AND ((ur.scope_type = 'system' AND ur.scope_id IS NULL)
                 OR (ur.scope_type = 'course' AND ur.scope_id = p_course))
      )
$function$;
ALTER FUNCTION identity_api.teacher_cohort_roster_identities(text,text,text,text,text[])
    OWNER TO os_agent_identity_owner;
REVOKE ALL ON FUNCTION identity_api.teacher_cohort_roster_identities(text,text,text,text,text[])
    FROM PUBLIC, os_agent_identity;
GRANT EXECUTE ON FUNCTION identity_api.teacher_cohort_roster_identities(text,text,text,text,text[])
    TO os_agent_runtime;
