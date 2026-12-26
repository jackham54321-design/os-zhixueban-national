REVOKE ALL ON public.teacher_progress_cohort_grants
    FROM PUBLIC, os_agent_runtime, os_agent_identity;
GRANT SELECT ON public.teacher_progress_cohort_grants TO os_agent_runtime, os_agent_identity_owner;
GRANT SELECT ON public.teacher_progress_cohort_grants TO os_agent_backup;
REVOKE EXECUTE ON FUNCTION identity_api.teacher_roster_identities(text,text,text,text[],text,text)
    FROM PUBLIC, os_agent_runtime, os_agent_identity;

CREATE OR REPLACE FUNCTION identity_api.teacher_cohort_roster_identities(
    p_token text, p_teacher text, p_course text, p_cohort text,
    p_students text[], p_version text, p_sha text
) RETURNS TABLE(user_id text, student_number text, full_name text)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog AS $function$
    SELECT r.user_id, r.student_number, r.full_name
    FROM identity_api.teacher_roster_identities(
        p_token, p_teacher, p_course, p_students, p_version, p_sha
    ) r
    JOIN public.enrollments e ON e.user_id = r.user_id AND e.course_id = p_course
    WHERE e.status = 'active' AND e.cohort_code = p_cohort
      AND EXISTS (
          SELECT 1 FROM public.teacher_progress_cohort_grants g
          WHERE g.teacher_id = p_teacher AND g.course_id = p_course AND g.cohort_code = p_cohort
      )
$function$;

ALTER FUNCTION identity_api.teacher_cohort_roster_identities(text,text,text,text,text[],text,text)
    OWNER TO os_agent_identity_owner;
REVOKE ALL ON FUNCTION identity_api.teacher_cohort_roster_identities(text,text,text,text,text[],text,text)
    FROM PUBLIC, os_agent_identity;
GRANT EXECUTE ON FUNCTION identity_api.teacher_cohort_roster_identities(text,text,text,text,text[],text,text)
    TO os_agent_runtime;
