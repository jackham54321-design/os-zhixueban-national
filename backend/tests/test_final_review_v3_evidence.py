from __future__ import annotations

import pytest

from os_agent_system.modules.learning.final_review_evidence import (
    FinalReviewEvidenceError,
    FinalReviewQuestionEvidence,
    KnowledgePointActionRoute,
    PrimaryQuestionMapping,
    build_final_review_v3_evidence,
    rank_final_review_v3_actions,
)
from os_agent_system.modules.learning.schemas import LearningNextTaskRead


def _routes() -> dict[str, KnowledgePointActionRoute]:
    return {
        "KP-01": KnowledgePointActionRoute(
            knowledge_point_source_id="KP-01",
            chapter_order=1,
            title="第一课",
            target_url=(
                "/learn/points/KP-01?courseId=course&stageId=STG-01"
                "&pathType=final_review"
            ),
            stage_source_id="STG-01",
            lesson_route_id="lesson-1",
            chapter_practice_title="第一章练习",
            chapter_practice_target_url="/learn/stages/FINAL-REVIEW-CHAPTER-1?courseId=course",
            chapter_practice_stage_source_id="FINAL-REVIEW-CHAPTER-1",
        ),
        "KP-03": KnowledgePointActionRoute(
            knowledge_point_source_id="KP-03",
            chapter_order=3,
            title="第三课",
            target_url=(
                "/learn/points/KP-03?courseId=course&stageId=STG-03"
                "&pathType=final_review"
            ),
            stage_source_id="STG-03",
            lesson_route_id="lesson-3",
            chapter_practice_title="第三章练习",
            chapter_practice_target_url="/learn/stages/FINAL-REVIEW-CHAPTER-3?courseId=course",
            chapter_practice_stage_source_id="FINAL-REVIEW-CHAPTER-3",
        ),
    }


def test_weighted_primary_evidence_prioritizes_the_single_wrong_point() -> None:
    evidence = build_final_review_v3_evidence(
        (
            FinalReviewQuestionEvidence("q1", 0.0, "objective", False),
            FinalReviewQuestionEvidence("q2", 1.0, "expression", True),
            FinalReviewQuestionEvidence("q3", 1.0, "integrated", True),
        ),
        {
            "q1": PrimaryQuestionMapping("q1", "KP-03", 3),
            "q2": PrimaryQuestionMapping("q2", "KP-01", 1),
            "q3": PrimaryQuestionMapping("q3", "KP-01", 1),
        },
    )

    assert evidence.weighted_average_score == pytest.approx(5 / 6)
    assert evidence.knowledge_points["KP-03"].evidence_weight == 1
    assert evidence.knowledge_points["KP-01"].evidence_weight == 5
    actions = rank_final_review_v3_actions(evidence, _routes(), ())
    assert actions[0].target_knowledge_point_source_id == "KP-03"


def test_ties_use_weight_then_error_count_chapter_and_source_id() -> None:
    evidence = build_final_review_v3_evidence(
        (
            FinalReviewQuestionEvidence("q1", 0.0, "objective", False),
            FinalReviewQuestionEvidence("q2", 0.0, "expression", False),
            FinalReviewQuestionEvidence("q3", 0.0, "integrated", False),
        ),
        {
            "q1": PrimaryQuestionMapping("q1", "KP-03", 3),
            "q2": PrimaryQuestionMapping("q2", "KP-01", 1),
            "q3": PrimaryQuestionMapping("q3", "KP-03", 3),
        },
    )
    assert [item.knowledge_point_source_id for item in evidence.weak_knowledge_points] == [
        "KP-03",
        "KP-01",
    ]

    error_tie = build_final_review_v3_evidence(
        (
            FinalReviewQuestionEvidence("qa", 0.5, "expression", False),
            FinalReviewQuestionEvidence("qb", 0.5, "expression", True),
        ),
        {
            "qa": PrimaryQuestionMapping("qa", "KP-B", 2),
            "qb": PrimaryQuestionMapping("qb", "KP-A", 1),
        },
    )
    assert [
        item.knowledge_point_source_id for item in error_tie.weak_knowledge_points
    ] == ["KP-B", "KP-A"]

    chapter_tie = build_final_review_v3_evidence(
        (
            FinalReviewQuestionEvidence("qc", 0.5, "expression", False),
            FinalReviewQuestionEvidence("qd", 0.5, "expression", False),
        ),
        {
            "qc": PrimaryQuestionMapping("qc", "KP-Z", 1),
            "qd": PrimaryQuestionMapping("qd", "KP-A", 2),
        },
    )
    assert [
        item.knowledge_point_source_id for item in chapter_tie.weak_knowledge_points
    ] == ["KP-Z", "KP-A"]

    source_tie = build_final_review_v3_evidence(
        (
            FinalReviewQuestionEvidence("qe", 0.5, "expression", False),
            FinalReviewQuestionEvidence("qf", 0.5, "expression", False),
        ),
        {
            "qe": PrimaryQuestionMapping("qe", "KP-Z", 1),
            "qf": PrimaryQuestionMapping("qf", "KP-A", 1),
        },
    )
    assert [
        item.knowledge_point_source_id for item in source_tie.weak_knowledge_points
    ] == ["KP-A", "KP-Z"]


def test_missing_or_non_unique_primary_mappings_fail_closed() -> None:
    attempts = (FinalReviewQuestionEvidence("q1", 1.0, "objective", True),)
    with pytest.raises(FinalReviewEvidenceError, match="primary_mapping_missing"):
        build_final_review_v3_evidence(attempts, {})
    with pytest.raises(FinalReviewEvidenceError, match="primary_mapping_invalid"):
        build_final_review_v3_evidence(
            attempts,
            {"q1": PrimaryQuestionMapping("other", "KP-01", 1)},
        )


def test_no_evidence_has_no_fake_zero_and_only_record_is_third_fallback() -> None:
    evidence = build_final_review_v3_evidence((), {})
    assert evidence.weighted_average_score is None
    assert rank_final_review_v3_actions(evidence, _routes(), ()) == ()


def test_record_fallback_never_occupies_a_primary_diagnostic_slot() -> None:
    evidence = build_final_review_v3_evidence(
        (
            FinalReviewQuestionEvidence("q1", 0.0, "objective", False),
            FinalReviewQuestionEvidence("q2", 0.0, "expression", False),
        ),
        {
            "q1": PrimaryQuestionMapping("q1", "KP-01", 1),
            "q2": PrimaryQuestionMapping("q2", "KP-03", 3),
        },
    )
    fallback = (
        LearningNextTaskRead(
            kind="review_route",
            title="旧学习记录路线",
            reason="旧 beginner 记录只能补在第三位。",
            target_url="/learn/stages/STG-OLD?courseId=course",
        ),
    )
    actions = rank_final_review_v3_actions(evidence, _routes(), fallback)
    assert [item.kind for item in actions] == [
        "review_weak_point",
        "review_weak_point",
        "record",
    ]
    assert actions[2].record_task == fallback[0]
    assert all("/learn/points/" in item.target_url for item in actions[:2])
    assert all("stageId=" in item.target_url for item in actions[:2])
    with pytest.raises(FinalReviewEvidenceError, match="action_route_missing"):
        rank_final_review_v3_actions(evidence, {"KP-01": _routes()["KP-01"]}, ())


def test_same_lesson_dedupe_uses_weakest_chapter_practice_as_second_action() -> None:
    evidence = build_final_review_v3_evidence(
        (
            FinalReviewQuestionEvidence("q1", 0.0, "objective", False),
            FinalReviewQuestionEvidence("q2", 0.0, "expression", False),
        ),
        {
            "q1": PrimaryQuestionMapping("q1", "KP-01", 1),
            "q2": PrimaryQuestionMapping("q2", "KP-03", 3),
        },
    )
    routes = _routes()
    routes["KP-03"] = KnowledgePointActionRoute(
        **{
            **routes["KP-03"].__dict__,
            "lesson_route_id": routes["KP-01"].lesson_route_id,
        }
    )

    actions = rank_final_review_v3_actions(evidence, routes, ())

    assert [item.kind for item in actions] == [
        "review_weak_point",
        "chapter_practice",
    ]
    assert actions[1].stage_source_id == "FINAL-REVIEW-CHAPTER-3"
