from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from sqlalchemy import Float, create_engine, text
from sqlalchemy.orm import Session

from os_agent_system.core.database import Base
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.content.materialization import (
    DIRECT_CONTENT_TABLES,
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentStagingRow,
    ContentVersion,
    KnowledgePoint,
    KnowledgeRelation,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    RemediationRoute,
    Rubric,
    StageBlueprint,
    TeachingContentBlock,
)

SQL = Path(__file__).resolve().parents[2] / "infra/postgres/content-materialization.sql"


def test_sql_materialization_tracks_current_table_and_float_schema():
    sql = SQL.read_text()
    tables = (*DIRECT_CONTENT_TABLES, "question_knowledge_points")
    for table in tables:
        assert "FROM public." + table in sql
    actual = {
        (table, column.name)
        for table in tables
        for column in Base.metadata.tables[table].columns
        if isinstance(column.type, Float)
    }
    assert actual == {
        ("knowledge_relations", "confidence"),
        ("rubrics", "total_points"),
        ("stage_blueprints", "pass_line"),
        ("stage_blueprints", "core_floor"),
        ("question_knowledge_points", "weight"),
    }


@pytest.fixture(scope="module")
def materialization_connection():
    url = os.environ.get("OS_AGENT_CONTENT_MATERIALIZATION_TEST_URL")
    if not url:
        pytest.skip(
            "OS_AGENT_CONTENT_MATERIALIZATION_TEST_URL must name an empty local test database"
        )
    engine = create_engine(url)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            assert (
                connection.scalar(
                    text("SELECT count(*) FROM pg_catalog.pg_tables WHERE schemaname='public'")
                )
                == 0
            ), "materialization tests require an empty dedicated database"
            Base.metadata.create_all(connection)
            with connection.connection.driver_connection.cursor() as cursor:
                cursor.execute(SQL.read_text(encoding="utf-8"))
            yield connection
        finally:
            transaction.rollback()
    engine.dispose()


@pytest.fixture
def candidate(materialization_connection):
    connection = materialization_connection
    savepoint = connection.begin_nested()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    version = ContentVersion(
        label="materialization-postgres-fixture",
        workbook_sha256="a" * 64,
        assets_sha256="b" * 64,
        source_workbook="fixture.xlsx",
        source_assets="fixture-assets",
        status="staging",
        validation_status="ready",
        teacher_approved=False,
    )
    session.add(version)
    session.flush()
    point = KnowledgePoint(
        content_version_id=version.id,
        source_id="KP-001",
        chapter_order=1,
        chapter="进程与线程",
        learning_unit="进程控制",
        node_type="knowledge_point",
        name="进程",
        aliases=["process"],
        difficulty="foundation",
        mastery_requirement="理解",
        teaching_scope="初学者路径",
        learning_objective="能解释进程与程序的区别",
        review_status="approved",
        raw_data={"unicode": "é", "nested": {"whole": 1.0, "small": 1e-6}},
    )
    session.add(point)
    session.flush()
    session.add_all(
        [
            ContentAsset(
                content_version_id=version.id,
                source_id="ASSET-001",
                asset_scope="knowledge",
                knowledge_point_source_id=point.source_id,
                question_source_id=None,
                asset_type="image",
                primary_relative_path="images/process.png",
                supplemental_relative_path=None,
                hash_manifest="{}",
                review_status="approved",
            ),
            ContentStagingRow(
                content_version_id=version.id,
                sheet_name="knowledge_points",
                row_number=1,
                source_key=point.source_id,
                payload={"order": 1.0, "label": "é"},
            ),
            KnowledgeRelation(
                content_version_id=version.id,
                source_id="REL-001",
                from_knowledge_point_id=point.id,
                to_knowledge_point_id=point.id,
                relation_type="self",
                description="关系",
                confidence=1.0,
                review_status="approved",
            ),
            LayeredContent(
                content_version_id=version.id,
                source_id="LAYER-001",
                knowledge_point_id=point.id,
                beginner_explanation="把程序想成菜谱，把进程想成正在做菜的厨房。",
                reinforcement_explanation="进程是程序的一次执行过程。",
                exam_extension="进程拥有独立地址空间。",
                guiding_questions="它和程序有什么区别?",
                review_status="approved",
            ),
            TeachingContentBlock(
                content_version_id=version.id,
                source_id="BLOCK-001",
                knowledge_point_id=point.id,
                block_order=1,
                block_type="paragraph",
                title="一句话",
                text="进程是正在运行的程序。",
                payload={"weight": 1.0},
                asset_source_id=None,
                source_reference="原创",
                review_status="approved",
            ),
        ]
    )
    session.flush()
    question = Question(
        content_version_id=version.id,
        source_id="Q-001",
        source_type="original",
        chapter="进程与线程",
        learning_unit="进程控制",
        question_type="single_choice",
        difficulty="foundation",
        audience="beginner",
        prompt="进程是?",
        options={"A": "程序的一次执行"},
        standard_answer="A",
        explanation="进程是程序的一次执行过程。",
        answer_status="approved",
        explanation_status="approved",
        review_status="approved",
        raw_data={"source": "原创"},
    )
    session.add(question)
    session.flush()
    stage = LearningStage(
        content_version_id=version.id,
        source_id="STAGE-001",
        stage_order=1,
        chapter_order=1,
        chapter="进程与线程",
        section_title="进程",
        difficulty_level="foundation",
        objective="理解进程",
        entrance_condition="无",
        pass_condition="答对",
        failure_action="补弱",
        fallback_target=None,
        parameter_status="approved",
    )
    session.add(stage)
    session.flush()
    session.add_all(
        [
            QuestionKnowledgePoint(
                question_id=question.id,
                knowledge_point_id=point.id,
                is_primary=True,
                weight=1.0,
            ),
            QuestionGovernance(
                content_version_id=version.id,
                question_id=question.id,
                standardized_type="single_choice",
                auto_score_eligibility="eligible",
                scoring_limit=None,
                source_governance_status="approved",
                default_pool_eligible=True,
                review_difficulty_band="foundation",
                risk_note=None,
            ),
            Rubric(
                content_version_id=version.id,
                source_id="RUBRIC-001",
                question_id=question.id,
                total_points=1.0,
                scoring_points={"A": 1.0},
                key_terms=["执行"],
                unacceptable_errors=None,
                auto_scoring_advice="匹配答案",
                review_status="approved",
            ),
            LearningStageKnowledgePoint(
                content_version_id=version.id,
                stage_id=stage.id,
                knowledge_point_id=point.id,
                position=1,
            ),
            StageBlueprint(
                content_version_id=version.id,
                source_id="BLUEPRINT-001",
                stage_id=stage.id,
                question_count=1,
                question_type_mix="single_choice",
                difficulty_mix="foundation",
                pass_line=1.0,
                core_floor=0.0,
                retest_opportunities=1,
                retest_policy="一次",
                review_knowledge_point_source_ids=[point.source_id],
                exclusion_rule=None,
                available_question_count=1,
                parameter_status="approved",
            ),
            RemediationRoute(
                content_version_id=version.id,
                source_id="REMEDIATION-001",
                knowledge_point_id=point.id,
                stage_id=stage.id,
                trigger_condition="答错",
                weakness_description="概念不清",
                steps="重读",
                practice_question_source_ids=[question.source_id],
                completion_standard="能解释",
                retest_strategy="重测",
                fallback_knowledge_point_source_id=None,
                rule_status="approved",
            ),
        ]
    )
    session.flush()
    try:
        yield session, connection, version
    finally:
        session.close()
        savepoint.rollback()


def test_empty_version_matches_python_and_function_is_not_public(materialization_connection):
    session = Session(bind=materialization_connection)
    try:
        python_digest = content_materialization_sha256(session, "empty-version")
        sql_digest = materialization_connection.scalar(
            text("SELECT content_api.materialization_sha256(:version_id)"),
            {"version_id": "empty-version"},
        )
        assert sql_digest == python_digest
        assert (
            materialization_connection.scalar(
                text(
                    "SELECT has_function_privilege("
                    "    'public',"
                    "    'content_api.materialization_sha256(text)',"
                    "    'EXECUTE'"
                    ")"
                )
            )
            is False
        )
    finally:
        session.close()


def test_candidate_and_float_mutations_match_python(candidate):
    session, connection, version = candidate
    python_digest = content_materialization_sha256(session, version.id)
    sql_digest = connection.scalar(
        text("SELECT content_api.materialization_sha256(:version_id)"),
        {"version_id": version.id},
    )
    assert sql_digest == python_digest

    relation = session.query(KnowledgeRelation).one()
    rubric = session.query(Rubric).one()
    blueprint = session.query(StageBlueprint).one()
    relation.confidence = 0.125
    rubric.total_points = 2.5
    blueprint.pass_line = 0.875
    blueprint.core_floor = 0.375
    session.flush()
    assert connection.scalar(
        text("SELECT content_api.materialization_sha256(:version_id)"),
        {"version_id": version.id},
    ) == content_materialization_sha256(session, version.id)


def test_function_is_invoker_with_fixed_search_path(materialization_connection):
    row = materialization_connection.execute(
        text(
            "SELECT p.prosecdef, p.proconfig "
            "FROM pg_catalog.pg_proc AS p "
            "JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'content_api' AND p.proname = 'materialization_sha256'"
        )
    ).one()
    assert row.prosecdef is False
    assert row.proconfig == ["search_path=pg_catalog"]


@pytest.mark.parametrize(
    "value",
    [1.0, 1_000_000.0, 1e15, 1e16, 1e-4, 1e-5, 1.2345678901234567e15, -0.0],
)
def test_float_renderer_matches_python_json(materialization_connection, value):
    sql_value = materialization_connection.scalar(
        text("SELECT content_api._canonical_float8(CAST(:value AS double precision))"),
        {"value": value},
    )
    assert sql_value == json.dumps(value, ensure_ascii=False)


@pytest.mark.parametrize(
    "raw",
    [
        '{"x":1.00,"z":-0,"a":1E-6}',
        '{"x":1,"x":2}',
        "1e+00",
        '{"array":[1.00,{"z":1,"z":2}],"汉":"\\u6c49"}',
    ],
)
def test_json_lexical_variants_follow_python_loads_semantics(materialization_connection, raw):
    actual = materialization_connection.scalar(
        text("SELECT content_api._canonical_json(CAST(:raw AS json))"), {"raw": raw}
    )
    assert actual == json.dumps(
        json.loads(raw), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def test_float_digest_ignores_caller_rounding_setting(materialization_connection):
    with materialization_connection.begin_nested():
        materialization_connection.execute(text("SET LOCAL extra_float_digits=0"))
        value = 0.12345678912345678
        actual = materialization_connection.scalar(
            text("SELECT content_api._canonical_float8(CAST(:value AS double precision))"),
            {"value": value},
        )
        assert actual == json.dumps(value)
