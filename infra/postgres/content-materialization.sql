-- Database-side verification of the content materialization contract.
--
-- This deliberately spells out every table instead of constructing SQL from a
-- table name.  The Python importer hashes canonical JSON rows in this order;
-- keeping the statements explicit makes the function safe to expose to the
-- narrow content-review/approval owners.

CREATE SCHEMA IF NOT EXISTS content_api;

CREATE OR REPLACE FUNCTION content_api._canonical_float8(p_value pg_catalog.float8)
RETURNS pg_catalog.text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SET search_path = pg_catalog
SET extra_float_digits = 3
AS $canonical_float$
DECLARE
    rendered pg_catalog.text;
    normalized pg_catalog.text;
    mantissa pg_catalog.text;
    digits pg_catalog.text;
    sign_prefix pg_catalog.text := '';
    exponent pg_catalog.int4;
    decimal_position pg_catalog.int4;
    integer_digits pg_catalog.int4;
BEGIN
    IF p_value IS NULL THEN
        RETURN 'null';
    END IF;
    -- PostgreSQL 17 and CPython both use shortest-round-trip rendering for
    -- ordinary finite float8 values.  The one observable difference is that
    -- PostgreSQL omits .0 for integral values; Python's json.dumps retains it.
    rendered := p_value::pg_catalog.text;
    -- PostgreSQL chooses scientific notation at a wider range than Python:
    -- Python uses fixed notation for exponents -4 through +15.  Expand only
    -- that range from the already-shortest PostgreSQL representation, keeping
    -- the round-trip digits intact (numeric casts would round large floats).
    normalized := pg_catalog.replace(rendered, 'E', 'e');
    IF normalized ~ '[e][+-]?[0-9]+$' THEN
        exponent := pg_catalog.split_part(normalized, 'e', 2)::pg_catalog.int4;
        IF exponent >= -4 AND exponent < 16 THEN
            IF pg_catalog.left(normalized, 1) IN ('-', '+') THEN
                sign_prefix := pg_catalog.left(normalized, 1);
                normalized := pg_catalog.substr(normalized, 2);
            END IF;
            mantissa := pg_catalog.split_part(normalized, 'e', 1);
            digits := pg_catalog.replace(mantissa, '.', '');
            integer_digits := pg_catalog.strpos(mantissa, '.') - 1;
            IF integer_digits < 0 THEN integer_digits := pg_catalog.length(mantissa); END IF;
            decimal_position := integer_digits + exponent;
            IF decimal_position <= 0 THEN
                rendered := sign_prefix || '0.' || pg_catalog.repeat('0', -decimal_position) || digits;
            ELSIF decimal_position >= pg_catalog.length(digits) THEN
                rendered := sign_prefix || digits || pg_catalog.repeat('0', decimal_position - pg_catalog.length(digits));
            ELSE
                rendered := sign_prefix || pg_catalog.left(digits, decimal_position) || '.' ||
                    pg_catalog.substr(digits, decimal_position + 1);
            END IF;
        END IF;
    END IF;
    IF rendered ~ '^[+-]?[0-9]+$' THEN
        rendered := rendered || '.0';
    END IF;
    RETURN rendered;
END
$canonical_float$;

CREATE OR REPLACE FUNCTION content_api._canonical_json(
    p_value pg_catalog.json,
    p_float_key pg_catalog.text DEFAULT NULL,
    p_float_value pg_catalog.float8 DEFAULT NULL
)
RETURNS pg_catalog.text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SET search_path = pg_catalog
AS $canonical_json$
DECLARE
    value_kind pg_catalog.text;
    result pg_catalog.text;
BEGIN
    IF p_value IS NULL THEN
        RETURN 'null';
    END IF;
    value_kind := pg_catalog.json_typeof(p_value);
    IF value_kind = 'object' THEN
        SELECT coalesce(
            pg_catalog.string_agg(
                pg_catalog.to_json(key)::pg_catalog.text || ':' ||
                CASE
                    WHEN p_float_key IS NOT NULL AND key = p_float_key
                        THEN content_api._canonical_float8(p_float_value)
                    ELSE content_api._canonical_json(value, NULL, NULL)
                END,
                ',' ORDER BY key COLLATE "C"
            ),
            ''
        )
        INTO result
        FROM (
            SELECT DISTINCT ON (key COLLATE "C") key,value
            FROM pg_catalog.json_each(p_value) WITH ORDINALITY AS pairs(key,value,position)
            ORDER BY key COLLATE "C",position DESC
        ) AS latest;
        RETURN '{' || result || '}';
    ELSIF value_kind = 'array' THEN
        SELECT coalesce(
            pg_catalog.string_agg(
                content_api._canonical_json(value, NULL, NULL),
                ',' ORDER BY ordinality
            ),
            ''
        )
        INTO result
        FROM pg_catalog.json_array_elements(p_value) WITH ORDINALITY AS items(value, ordinality);
        RETURN '[' || result || ']';
    ELSIF value_kind = 'string' THEN
        -- #>> decodes input escapes; to_json then emits the UTF-8 form expected
        -- by json.dumps(..., ensure_ascii=False), with JSON string escaping.
        RETURN pg_catalog.to_json(p_value #>> '{}')::pg_catalog.text;
    ELSIF value_kind = 'number' THEN
        IF p_value::text ~ '[.eE]' THEN
            RETURN content_api._canonical_float8(p_value::text::pg_catalog.float8);
        END IF;
        RETURN p_value::text::pg_catalog.numeric::text;
    ELSE
        RETURN btrim(p_value::pg_catalog.text);
    END IF;
END
$canonical_json$;

CREATE OR REPLACE FUNCTION content_api._canonical_json_two_float8(
    p_value pg_catalog.json,
    p_float_key_1 pg_catalog.text,
    p_float_value_1 pg_catalog.float8,
    p_float_key_2 pg_catalog.text,
    p_float_value_2 pg_catalog.float8
)
RETURNS pg_catalog.text
LANGUAGE plpgsql
IMMUTABLE
CALLED ON NULL INPUT
SET search_path = pg_catalog
AS $canonical_json_two_float$
DECLARE
    value_kind pg_catalog.text;
    result pg_catalog.text;
BEGIN
    IF p_value IS NULL THEN RETURN 'null'; END IF;
    value_kind := pg_catalog.json_typeof(p_value);
    IF value_kind = 'object' THEN
        SELECT coalesce(
            pg_catalog.string_agg(
                pg_catalog.to_json(key)::pg_catalog.text || ':' ||
                CASE
                    WHEN key = p_float_key_1
                        THEN content_api._canonical_float8(p_float_value_1)
                    WHEN key = p_float_key_2
                        THEN content_api._canonical_float8(p_float_value_2)
                    ELSE content_api._canonical_json(value)
                END,
                ',' ORDER BY key COLLATE "C"
            ),
            ''
        )
        INTO result
        FROM (
            SELECT DISTINCT ON (key COLLATE "C") key,value
            FROM pg_catalog.json_each(p_value) WITH ORDINALITY AS pairs(key,value,position)
            ORDER BY key COLLATE "C",position DESC
        ) AS latest;
        RETURN '{' || result || '}';
    ELSIF value_kind = 'array' THEN
        SELECT coalesce(
            pg_catalog.string_agg(
                content_api._canonical_json(value),
                ',' ORDER BY ordinality
            ),
            ''
        )
        INTO result
        FROM pg_catalog.json_array_elements(p_value) WITH ORDINALITY AS items(value, ordinality);
        RETURN '[' || result || ']';
    ELSIF value_kind = 'string' THEN
        RETURN pg_catalog.to_json(p_value #>> '{}')::pg_catalog.text;
    ELSE
        RETURN content_api._canonical_json(p_value);
    END IF;
END
$canonical_json_two_float$;

CREATE OR REPLACE FUNCTION content_api.materialization_sha256(p_content_version_id pg_catalog.text)
RETURNS pg_catalog.text
LANGUAGE plpgsql
STABLE
SECURITY INVOKER
STRICT
SET search_path = pg_catalog
AS $materialization$
DECLARE
    stream pg_catalog.text := '';
    rows_text pg_catalog.text;
BEGIN
    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.content_assets AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'content_assets' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.content_staging_rows AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'content_staging_rows' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.knowledge_points AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'knowledge_points' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t), 'confidence', t.confidence),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t), 'confidence', t.confidence) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.knowledge_relations AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'knowledge_relations' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.layered_contents AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'layered_contents' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.teaching_content_blocks AS t
    WHERE t.content_version_id = p_content_version_id;
    -- The legacy Python contract omits this table marker when it has no rows.
    IF rows_text <> '' THEN stream := stream || 'teaching_content_blocks' || E'\n' || rows_text || E'\n'; END IF;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.questions AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'questions' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.question_governance AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'question_governance' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t), 'total_points', t.total_points),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t), 'total_points', t.total_points) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.rubrics AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'rubrics' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.learning_stages AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'learning_stages' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.learning_stage_knowledge_points AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'learning_stage_knowledge_points' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(
            content_api._canonical_json_two_float8(
                pg_catalog.row_to_json(t), 'pass_line', t.pass_line,
                'core_floor', t.core_floor
            ),
            E'\n' ORDER BY content_api._canonical_json_two_float8(
                pg_catalog.row_to_json(t), 'pass_line', t.pass_line,
                'core_floor', t.core_floor
            ) COLLATE "C"
        ),
        ''
    ) INTO rows_text FROM public.stage_blueprints AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'stage_blueprints' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(content_api._canonical_json(pg_catalog.row_to_json(t)),
                              E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(t)) COLLATE "C"),
        ''
    ) INTO rows_text FROM public.remediation_routes AS t
    WHERE t.content_version_id = p_content_version_id;
    stream := stream || 'remediation_routes' || E'\n' || CASE WHEN rows_text = '' THEN '' ELSE rows_text || E'\n' END;

    SELECT coalesce(
        pg_catalog.string_agg(
            content_api._canonical_json(pg_catalog.row_to_json(l), 'weight', l.weight),
            E'\n' ORDER BY content_api._canonical_json(pg_catalog.row_to_json(l), 'weight', l.weight) COLLATE "C"
        ),
        ''
    ) INTO rows_text
    FROM public.question_knowledge_points AS l
    JOIN public.questions AS q ON q.id = l.question_id
    WHERE q.content_version_id = p_content_version_id;
    stream := stream || 'question_knowledge_points' || E'\n';
    IF rows_text <> '' THEN stream := stream || rows_text || E'\n'; END IF;

    RETURN pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(stream, 'UTF8')), 'hex');
END
$materialization$;

REVOKE ALL ON FUNCTION content_api._canonical_float8(pg_catalog.float8) FROM PUBLIC;
REVOKE ALL ON FUNCTION content_api._canonical_json(pg_catalog.json, pg_catalog.text, pg_catalog.float8) FROM PUBLIC;
REVOKE ALL ON FUNCTION content_api._canonical_json_two_float8(pg_catalog.json, pg_catalog.text, pg_catalog.float8, pg_catalog.text, pg_catalog.float8) FROM PUBLIC;
REVOKE ALL ON FUNCTION content_api.materialization_sha256(pg_catalog.text) FROM PUBLIC;

-- The boundary installer creates these NOLOGIN owners before sourcing this
-- file.  The existence guard keeps this helper independently testable in an
-- empty database without creating or altering any cluster role.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'os_agent_content_review_owner') THEN
        EXECUTE 'GRANT EXECUTE ON FUNCTION content_api._canonical_float8(pg_catalog.float8), '
            'content_api._canonical_json(pg_catalog.json, pg_catalog.text, pg_catalog.float8), '
            'content_api._canonical_json_two_float8(pg_catalog.json, pg_catalog.text, pg_catalog.float8, pg_catalog.text, pg_catalog.float8), '
            'content_api.materialization_sha256(pg_catalog.text) TO os_agent_content_review_owner';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'os_agent_content_approval_owner') THEN
        EXECUTE 'GRANT EXECUTE ON FUNCTION content_api._canonical_float8(pg_catalog.float8), '
            'content_api._canonical_json(pg_catalog.json, pg_catalog.text, pg_catalog.float8), '
            'content_api._canonical_json_two_float8(pg_catalog.json, pg_catalog.text, pg_catalog.float8, pg_catalog.text, pg_catalog.float8), '
            'content_api.materialization_sha256(pg_catalog.text) TO os_agent_content_approval_owner';
    END IF;
END
$grants$;
