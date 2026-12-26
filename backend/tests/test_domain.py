from __future__ import annotations

import pytest

from os_agent_system.modules.learning import domain
from os_agent_system.modules.learning.domain import (
    InsufficientQuestionPool,
    QuestionCandidate,
    ScoredEvidence,
    assemble_blueprint_questions,
    assemble_questions,
    blueprint_type_targets,
    evaluate_stage,
    remaining_retest_opportunities,
    update_mastery,
)

ADAPTIVE_RETEST_POLICY = (
    "薄弱点小题量重测 (教师批准2026-07-30): "
    "题量=min(阶段题量,6,2x薄弱点数,安全题池上限), 下限2题."
)


def test_assembly_is_deterministic_and_respects_exclusions() -> None:
    pool = [f"Q-{number:04d}" for number in range(1, 11)]
    selected = assemble_questions(pool, 4, {"Q-0001", "Q-0002"}, random_seed=42)

    assert selected == assemble_questions(pool, 4, {"Q-0001", "Q-0002"}, random_seed=42)
    assert len(selected) == len(set(selected)) == 4
    assert not set(selected) & {"Q-0001", "Q-0002"}


def test_assembly_rejects_exhausted_no_repeat_pool() -> None:
    with pytest.raises(InsufficientQuestionPool) as raised:
        assemble_questions(["Q-1", "Q-2"], 2, {"Q-1"}, random_seed=7)

    assert raised.value.requested == 2
    assert raised.value.available == 1


@pytest.mark.parametrize(
    ("retests", "attempts", "passed", "expected"),
    [
        (2, 0, None, 2),
        (2, 1, False, 2),
        (2, 2, False, 1),
        (2, 3, False, 0),
        (2, 4, False, 0),
        (2, 1, True, 0),
        (0, 1, False, 0),
    ],
)
def test_remaining_retest_opportunities(
    retests: int,
    attempts: int,
    passed: bool | None,
    expected: int,
) -> None:
    assert remaining_retest_opportunities(
        retest_opportunities=retests,
        attempts_used=attempts,
        latest_passed=passed,
    ) == expected


@pytest.mark.parametrize(
    ("retests", "attempts"),
    [(-1, 0), (1, -1)],
)
def test_remaining_retest_opportunities_rejects_negative_facts(
    retests: int,
    attempts: int,
) -> None:
    with pytest.raises(ValueError, match="must be non-negative"):
        remaining_retest_opportunities(
            retest_opportunities=retests,
            attempts_used=attempts,
            latest_passed=False,
        )


def test_blueprint_assembly_enforces_type_duplicate_asset_and_weak_point_rules() -> None:
    candidates = [
        QuestionCandidate("Q-1", "选择题", "基础", ("KP-1",), "DUP-1"),
        QuestionCandidate("Q-2", "选择题", "基础", ("KP-2",), "DUP-1"),
        QuestionCandidate("Q-3", "选择题", "核心", ("KP-WEAK",)),
        QuestionCandidate("Q-4", "判断题", "核心", ("KP-WEAK",)),
        QuestionCandidate(
            "Q-5",
            "填空题",
            "核心",
            ("KP-2",),
            asset_ready=False,
        ),
        QuestionCandidate("Q-6", "简答题", "核心", ("KP-1",)),
        QuestionCandidate("Q-7", "综合题", "进阶", ("KP-WEAK",)),
        QuestionCandidate("Q-8", "选择题", "核心", ("KP-2",)),
    ]
    targets = blueprint_type_targets(
        "目标比例: 选择题50%; 判断/填空题30%; 简答/综合题20%.",
        question_count=4,
    )

    selected = assemble_blueprint_questions(
        candidates,
        question_count=4,
        excluded_source_ids={"Q-2"},
        random_seed=42,
        type_targets=targets,
        preferred_knowledge_point_source_ids={"KP-WEAK"},
        preferred_difficulty="核心",
    )

    assert selected == assemble_blueprint_questions(
        candidates,
        question_count=4,
        excluded_source_ids={"Q-2"},
        random_seed=42,
        type_targets=targets,
        preferred_knowledge_point_source_ids={"KP-WEAK"},
        preferred_difficulty="核心",
    )
    assert "Q-2" not in selected
    assert "Q-5" not in selected
    chosen = [item for item in candidates if item.source_id in selected]
    assert sum(item.type_group == "choice" for item in chosen) == 2
    assert sum(item.type_group == "objective_other" for item in chosen) == 1
    assert sum(item.type_group == "subjective" for item in chosen) == 1
    assert any("KP-WEAK" in item.knowledge_point_source_ids for item in chosen)
    duplicate_groups = [
        item.duplicate_group for item in chosen if item.duplicate_group is not None
    ]
    assert len(duplicate_groups) == len(set(duplicate_groups))


def test_blueprint_assembly_fails_when_duplicate_groups_reduce_capacity() -> None:
    candidates = [
        QuestionCandidate("Q-1", "选择题", "基础", ("KP-1",), "DUP-1"),
        QuestionCandidate("Q-2", "选择题", "基础", ("KP-1",), "DUP-1"),
        QuestionCandidate("Q-3", "选择题", "基础", ("KP-1",), "DUP-1"),
    ]

    with pytest.raises(InsufficientQuestionPool) as raised:
        assemble_blueprint_questions(
            candidates,
            question_count=2,
            excluded_source_ids=set(),
            random_seed=7,
            type_targets={"choice": 2},
        )

    assert raised.value.available == 1


def test_adaptive_retest_count_is_bounded_by_weakness_and_safe_pool_capacity() -> None:
    calculator = getattr(domain, "adaptive_retest_question_count", None)

    assert callable(calculator), "adaptive retest calculator is not implemented"
    assert calculator(
        policy=ADAPTIVE_RETEST_POLICY,
        initial_question_count=10,
        retest_opportunities=2,
        pool_capacity=17,
        weak_knowledge_point_count=2,
    ) == 4
    assert calculator(
        policy=ADAPTIVE_RETEST_POLICY,
        initial_question_count=5,
        retest_opportunities=2,
        pool_capacity=7,
        weak_knowledge_point_count=3,
    ) == 2


def test_adaptive_retest_fails_closed_when_two_questions_cannot_be_guaranteed() -> None:
    calculator = getattr(domain, "adaptive_retest_question_count", None)

    assert callable(calculator), "adaptive retest calculator is not implemented"
    with pytest.raises(InsufficientQuestionPool) as raised:
        calculator(
            policy=ADAPTIVE_RETEST_POLICY,
            initial_question_count=5,
            retest_opportunities=2,
            pool_capacity=6,
            weak_knowledge_point_count=1,
        )

    assert raised.value.requested == 2
    assert raised.value.available == 1


def test_mastery_update_is_bounded_and_confidence_weighted() -> None:
    high_confidence = update_mastery(0.4, 1.0, 1.0)
    low_confidence = update_mastery(0.4, 1.0, 0.0)

    assert high_confidence == 0.61
    assert low_confidence == 0.49
    assert update_mastery(1.0, 1.0, 1.0) == 1.0


def test_review_interval_ladder_advances_without_sm2_floats() -> None:
    calculator = getattr(domain, "next_review_interval_days", None)

    assert callable(calculator), "review interval ladder is not implemented"
    assert calculator(None) == 1
    assert calculator(1) == 3
    assert calculator(3) == 7
    assert calculator(7) == 14
    assert calculator(14) == 30
    assert calculator(30) == 30
    assert calculator(2) == 3


def test_stage_evaluation_applies_total_and_core_floors() -> None:
    result = evaluate_stage(
        [
            ScoredEvidence(0.9, ("KP-1",), core=True),
            ScoredEvidence(0.5, ("KP-2",), core=False),
        ],
        pass_line=0.65,
        core_floor=0.8,
    )

    assert result.score == 0.7
    assert result.core_score == 0.9
    assert result.passed is True
    assert result.weak_knowledge_point_source_ids == ("KP-2",)


def test_stage_evaluation_ranks_evidence_and_keeps_only_three_weak_points() -> None:
    result = evaluate_stage(
        [
            ScoredEvidence(0.0, ("KP-Z",), weight=1.0),
            ScoredEvidence(0.0, ("KP-A",), weight=1.0),
            ScoredEvidence(0.4, ("KP-A",), weight=1.0),
            ScoredEvidence(0.4, ("KP-B",), weight=1.0),
            ScoredEvidence(0.5, ("KP-C",), weight=1.0),
            ScoredEvidence(0.9, ("KP-OK",), weight=1.0),
        ],
        pass_line=0.8,
        core_floor=None,
    )

    assert result.weak_knowledge_point_source_ids == ("KP-Z", "KP-A", "KP-B")
    assert result.weakness_evidence[1].weighted_average_score == 0.2
    assert result.weakness_evidence[1].evidence_count == 2
    assert result.weakness_evidence[1].below_weakness_line_count == 2
