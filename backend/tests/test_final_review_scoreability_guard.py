from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from sqlalchemy import select

from os_agent_system.modules.content.models import (
    KnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    Rubric,
)
from os_agent_system.modules.learning import api as learning_api


class _FakeState:
    settings = SimpleNamespace(
        final_review_stage_source_ids=("STG-01-1",),
    )
    content_asset_registry = SimpleNamespace(
        root_for=lambda _settings, _assets_sha256: None,
    )


class _FakeApp:
    state = _FakeState()


class _FakeRequest:
    app = _FakeApp()


def _add_unscoreable_rubric_question(
    database: Any,
    seeded_ids: dict[str, str],
    *,
    review_difficulty_band: str | None = None,
) -> None:
    """Seed a pool-eligible rubric_assisted question that has NO usable rubric."""
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id
                == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-01-001",
            )
        )
        assert point is not None
        question = Question(
            content_version_id=seeded_ids["content_version_id"],
            source_id="Q-RUBRIC-1",
            source_type="fixture",
            chapter="进程管理",
            question_type="short_answer",
            prompt="简答题(无量规)",
            standard_answer="参考答案要点",
            review_status="approved",
        )
        session.add(question)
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
                    content_version_id=seeded_ids["content_version_id"],
                    question_id=question.id,
                    standardized_type="short_answer",
                    auto_score_eligibility="rubric_assisted",
                    source_governance_status="approved",
                    default_pool_eligible=True,
                    review_difficulty_band=review_difficulty_band,
                ),
            ]
        )


def test_final_review_pool_excludes_rubric_question_without_usable_rubric(
    database: Any, seeded_ids: dict[str, str]
) -> None:
    _add_unscoreable_rubric_question(database, seeded_ids)
    with database.session_factory() as session:
        candidates_by_chapter = learning_api._final_review_candidates_by_chapter(
            session,
            _FakeRequest(),  # type: ignore[arg-type]
            content_version_id=seeded_ids["content_version_id"],
        )
    all_sources = {
        candidate.source_id
        for candidates in candidates_by_chapter.values()
        for candidate in candidates
    }
    assert "Q-RUBRIC-1" not in all_sources


def test_final_review_pool_keeps_rubric_question_with_usable_rubric(
    database: Any, seeded_ids: dict[str, str]
) -> None:
    _add_unscoreable_rubric_question(database, seeded_ids)
    with database.session_factory.begin() as session:
        question = session.scalar(
            select(Question).where(Question.source_id == "Q-RUBRIC-1")
        )
        assert question is not None
        session.add(
            Rubric(
                content_version_id=seeded_ids["content_version_id"],
                source_id="RB-Q-RUBRIC-1",
                question_id=question.id,
                total_points=10.0,
                scoring_points=[{"key": "k1", "points": 5.0}],
                review_status="approved",
            )
        )
    with database.session_factory() as session:
        candidates_by_chapter = learning_api._final_review_candidates_by_chapter(
            session,
            _FakeRequest(),  # type: ignore[arg-type]
            content_version_id=seeded_ids["content_version_id"],
        )
    all_sources = {
        candidate.source_id
        for candidates in candidates_by_chapter.values()
        for candidate in candidates
    }
    assert "Q-RUBRIC-1" in all_sources


def test_final_review_pool_requires_one_approved_complete_rubric(
    database: Any, seeded_ids: dict[str, str]
) -> None:
    _add_unscoreable_rubric_question(
        database,
        seeded_ids,
        review_difficulty_band="core",
    )

    def candidate_sources() -> set[str]:
        with database.session_factory() as session:
            candidates_by_chapter = learning_api._final_review_candidates_by_chapter(
                session,
                _FakeRequest(),  # type: ignore[arg-type]
                content_version_id=seeded_ids["content_version_id"],
            )
        return {
            candidate.source_id
            for candidates in candidates_by_chapter.values()
            for candidate in candidates
        }

    with database.session_factory.begin() as session:
        question = session.scalar(
            select(Question).where(Question.source_id == "Q-RUBRIC-1")
        )
        assert question is not None
        rubric = Rubric(
            content_version_id=seeded_ids["content_version_id"],
            source_id="RB-Q-RUBRIC-1-DRAFT",
            question_id=question.id,
            total_points=10.0,
            scoring_points=[{"key": "k1", "points": 10.0}],
            review_status="draft",
        )
        session.add(rubric)

    assert "Q-RUBRIC-1" not in candidate_sources()

    with database.session_factory.begin() as session:
        rubric = session.scalar(
            select(Rubric).where(Rubric.source_id == "RB-Q-RUBRIC-1-DRAFT")
        )
        assert rubric is not None
        rubric.review_status = "approved"
        rubric.scoring_points = []

    assert "Q-RUBRIC-1" not in candidate_sources()

    with database.session_factory.begin() as session:
        rubric = session.scalar(
            select(Rubric).where(Rubric.source_id == "RB-Q-RUBRIC-1-DRAFT")
        )
        assert rubric is not None
        rubric.scoring_points = [{"key": "k1", "points": 10.0}]

    assert "Q-RUBRIC-1" in candidate_sources()

    with database.session_factory.begin() as session:
        question = session.scalar(
            select(Question).where(Question.source_id == "Q-RUBRIC-1")
        )
        assert question is not None
        session.add(
            Rubric(
                content_version_id=seeded_ids["content_version_id"],
                source_id="RB-Q-RUBRIC-1-SECOND",
                question_id=question.id,
                total_points=10.0,
                scoring_points=[{"key": "k1", "points": 10.0}],
                review_status="approved",
            )
        )

    assert "Q-RUBRIC-1" not in candidate_sources()


def test_final_review_pool_keeps_legacy_draft_rubric_when_it_is_usable(
    database: Any, seeded_ids: dict[str, str]
) -> None:
    _add_unscoreable_rubric_question(database, seeded_ids)
    with database.session_factory.begin() as session:
        question = session.scalar(
            select(Question).where(Question.source_id == "Q-RUBRIC-1")
        )
        assert question is not None
        rubric = Rubric(
            content_version_id=seeded_ids["content_version_id"],
            source_id="RB-Q-RUBRIC-1-LEGACY-DRAFT",
            question_id=question.id,
            total_points=10.0,
            scoring_points=[{"key": "k1", "points": 10.0}],
            review_status="draft",
        )
        session.add(rubric)
        session.flush()
        assert (
            learning_api._require_rubric(
                session,
                content_version_id=seeded_ids["content_version_id"],
                question=question,
            ).id
            == rubric.id
        )

    with database.session_factory() as session:
        candidates_by_chapter = learning_api._final_review_candidates_by_chapter(
            session,
            _FakeRequest(),  # type: ignore[arg-type]
            content_version_id=seeded_ids["content_version_id"],
        )
    assert "Q-RUBRIC-1" in {
        candidate.source_id
        for candidates in candidates_by_chapter.values()
        for candidate in candidates
    }
