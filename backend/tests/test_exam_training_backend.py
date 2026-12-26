from __future__ import annotations

from conftest import FIXTURE_CONSENT_POLICY_SHA256, FIXTURE_PEPPER
from pydantic import SecretStr
from sqlalchemy import inspect, select
from test_supplied_exam_materials import material

from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.core.security import Principal, RoleAssignment
from os_agent_system.modules.content.models import (
    CoursePathContentBinding,
    KnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    User,
)
from os_agent_system.modules.identity.models import AccessToken
from os_agent_system.modules.learning.exam_training import (
    DraftRequest,
    ExamTrainingService,
    PracticeCreateRequest,
    SubmitRequest,
    _complete_submission,
    _frequency_windows,
    _parse_feedback,
)
from os_agent_system.modules.learning.navigation import _supplied_past_exam_question


def test_native_training_records_are_separate_from_formal_attempts(database: Database) -> None:
    tables = set(inspect(database.engine).get_table_names())
    assert "exam_practice_attempts" in tables
    assert "exam_practice_draft_revisions" in tables
    assert "exam_practice_submissions" in tables
    assert "exam_practice_review_items" in tables
    assert "stage_attempts" in tables
    assert "question_attempts" in tables


def test_runtime_revision_and_privacy_plan_cover_native_training() -> None:
    from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION
    from os_agent_system.modules.identity.deletion import CASCADE_USER_COLUMNS

    assert EXPECTED_ALEMBIC_REVISION == "b9d4e5f6a7c8"
    assert {table for table, column in CASCADE_USER_COLUMNS if column == "user_id"} >= {
        "exam_practice_attempts",
        "exam_practice_draft_revisions",
        "exam_practice_submissions",
        "exam_practice_review_items",
        "email_verification_codes",
    }


def test_feedback_schema_never_accepts_numeric_formal_score() -> None:
    assert (
        _parse_feedback(
            '{"schema_version":"exam-answer-feedback-v1","points":[],"formal_score":0.8}'
        )
        is None
    )


def test_frequency_windows_count_unique_exam_identity_not_prediction() -> None:
    from types import SimpleNamespace

    def row(year: int, number: int, topic: str, kind: str = "single_choice"):
        return (Question(learning_unit=topic), SimpleNamespace(
            year=year, exam_question_number=number, question_type=kind,
        ), "point")

    windows = _frequency_windows([
        row(2009, 23, "调度"), row(2016, 46, "调度", "comprehensive"),
        row(2017, 23, "调度"), row(2022, 23, "内存"),
        row(2026, 29, "内存"), row(2026, 29, "内存"),
    ])
    assert [w["question_count"] for w in windows] == [5, 3, 2]
    assert windows[0]["comprehensive_count"] == 1
    assert windows[0]["topic_counts"] == [
        {"topic": "调度", "count": 3}, {"topic": "内存", "count": 2}
    ]
    assert all("不是未来命题概率" in window["scope_note"] for window in windows)


def test_partial_answer_is_rejected_before_reference_release() -> None:
    record = material(comprehensive=True)
    question = Question(
        source_id=record["source_id"],
        source_type="所供统考真题",
        prompt=record["prompt"],
        options=record["options"],
        standard_answer=record["standard_answer"],
        answer_status="verified",
        review_status="approved",
        raw_data={"解析原创声明": "original", "真题资料JSON": record["metadata"]},
    )
    verified = _supplied_past_exam_question(question)
    assert verified is not None
    assert not _complete_submission(verified, {"response": {1: ""}, "skipped": False})
    assert _complete_submission(verified, {"response": {1: "给出理由"}, "skipped": False})


def test_feedback_schema_requires_grounded_fields() -> None:
    assert (
        _parse_feedback(
            '{"schema_version":"exam-answer-feedback-v1","points":['
            '{"source_id":"Q1","completed_points":[],"missing_problems":[],'
            '"reasons":["依据已核验题设"],"next_step":"复习","evidence_refs":["Q1"]}]}'
        )
        is not None
    )


def test_submission_releases_only_its_own_answer(
    database: Database, seeded_ids: dict[str, str], normal_privacy_consent: None,
) -> None:
    record = material()
    with database.session_factory.begin() as db:
        db.add(
            CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="exam_408",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )
        question = Question(
            content_version_id=seeded_ids["content_version_id"],
            source_id=record["source_id"],
            source_type="所供统考真题",
            chapter="进程管理",
            question_type="single_choice",
            prompt=record["prompt"],
            options=record["options"],
            standard_answer=record["standard_answer"],
            answer_status="verified",
            review_status="approved",
            raw_data={"解析原创声明": "original", "真题资料JSON": record["metadata"]},
        )
        point = db.scalar(select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001"))
        assert point is not None
        db.add(question)
        db.flush()
        db.add(QuestionKnowledgePoint(question_id=question.id, knowledge_point_id=point.id))
        db.add(
            QuestionGovernance(
                content_version_id=seeded_ids["content_version_id"],
                question_id=question.id,
                standardized_type="single_choice",
                auto_score_eligibility="eligible",
                source_governance_status="approved",
                default_pool_eligible=False,
            )
        )
        user = db.scalar(select(User).order_by(User.created_at))
        assert user is not None
        token = db.scalar(select(AccessToken).where(AccessToken.user_id == user.id))
        assert token is not None
    principal = Principal(
        user_id=user.id,
        access_token_id=token.id,
        roles=frozenset({"student"}),
        role_assignments=(RoleAssignment("student", "course", seeded_ids["course_id"]),),
    )
    settings = Settings(
        environment="test",
        database_url=str(database.engine.url),
        auth_token_pepper=SecretStr(FIXTURE_PEPPER),
        pilot_consent_policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        beginner_stage_source_ids=["STG-01-1"],
    )
    service = ExamTrainingService(session_factory=database.session_factory, settings=settings)
    practice = service.create_attempt(
        principal,
        PracticeCreateRequest(
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            mode="question",
            question_source_id=record["source_id"],
        ),
    )
    assert practice.questions[0].standard_answer is None
    service.save_draft(
        principal,
        practice.id,
        record["source_id"],
        DraftRequest(expected_revision=0, response="A"),
    )
    submitted = service.submit(
        principal,
        practice.id,
        SubmitRequest(expected_revision=1),
        "exam-submit:test-1",
    )
    assert submitted["formal_score"] is None
    reloaded = service.get_attempt(principal, practice.id)
    assert reloaded.questions[0].standard_answer == "A"
