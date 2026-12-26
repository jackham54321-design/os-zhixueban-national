from __future__ import annotations

import pytest

from os_agent_system.modules.learning.domain import QuestionCandidate
from os_agent_system.modules.learning.final_review_diagnostic import (
    FINAL_REVIEW_QUESTIONS_PER_CHAPTER,
    FinalReviewPoolError,
    assemble_balanced_final_review_questions,
    assemble_chapter_practice_questions,
)


def _candidate(
    source_id: str,
    *,
    question_type: str,
    difficulty: str = "核心",
    duplicate_group: str | None = None,
) -> QuestionCandidate:
    return QuestionCandidate(
        source_id=source_id,
        question_type=question_type,
        difficulty=difficulty,
        knowledge_point_source_ids=(f"KP-{source_id}",),
        duplicate_group=duplicate_group,
        asset_ready=True,
    )


def test_chapter_practice_respects_custom_count_and_covers_all_difficulties() -> None:
    candidates = [
        _candidate(f"B-{index:02d}", question_type="选择题", difficulty="基础")
        for index in range(1, 31)
    ] + [
        _candidate(f"C-{index:02d}", question_type="选择题", difficulty="核心")
        for index in range(1, 21)
    ] + [
        _candidate(f"A-{index:02d}", question_type="综合题", difficulty="进阶")
        for index in range(1, 11)
    ]

    selected = assemble_chapter_practice_questions(
        candidates,
        question_count=35,
        random_seed=20260828,
    )
    difficulty_by_source = {
        candidate.source_id: candidate.difficulty for candidate in candidates
    }

    assert len(selected) == 35
    assert len(set(selected)) == 35
    assert {difficulty_by_source[source_id] for source_id in selected} == {
        "基础",
        "核心",
        "进阶",
    }
    assert selected == assemble_chapter_practice_questions(
        candidates,
        question_count=35,
        random_seed=20260828,
    )


def test_chapter_practice_rejects_inventory_overflow() -> None:
    candidates = [
        _candidate(f"Q-{index:02d}", question_type="选择题", difficulty="基础")
        for index in range(20)
    ]
    with pytest.raises(FinalReviewPoolError) as caught:
        assemble_chapter_practice_questions(
            candidates,
            question_count=21,
            random_seed=1,
        )
    assert caught.value.requested == 21
    assert caught.value.available == 20


def test_final_review_targets_twenty_per_chapter_with_type_decline() -> None:
    """每章目标 20 题，且题型数量严格递减:选择 > 综合 > 简答。"""
    candidates = {
        1: (
            [_candidate(f"C1-Q{i:02d}", question_type="选择题") for i in range(1, 21)]
            + [_candidate(f"C1-S{i:02d}", question_type="简答题") for i in range(1, 11)]
            + [_candidate(f"C1-Z{i:02d}", question_type="综合题") for i in range(1, 13)]
            + [_candidate(f"C1-J{i:02d}", question_type="判断题") for i in range(1, 9)]
        ),
        2: (
            [_candidate(f"C2-Q{i:02d}", question_type="选择题") for i in range(1, 21)]
            + [_candidate(f"C2-S{i:02d}", question_type="简答题") for i in range(1, 11)]
            + [_candidate(f"C2-Z{i:02d}", question_type="综合题") for i in range(1, 13)]
        ),
    }

    first = assemble_balanced_final_review_questions(
        candidates,
        chapter_orders=(1, 2),
        questions_per_chapter=FINAL_REVIEW_QUESTIONS_PER_CHAPTER,
        random_seed=20260827,
    )
    second = assemble_balanced_final_review_questions(
        candidates,
        chapter_orders=(1, 2),
        questions_per_chapter=FINAL_REVIEW_QUESTIONS_PER_CHAPTER,
        random_seed=20260827,
    )

    assert first == second  # deterministic
    for chapter_prefix in ("C1-", "C2-"):
        chapter = [item for item in first if item.startswith(chapter_prefix)]
        per_type = _type_counts(chapter, candidates[int(chapter_prefix[1])])
        # 三种正式类型 选择 > 综合 > 简答
        assert per_type["choice"] > per_type["comprehensive"]
        assert per_type["comprehensive"] > per_type["short_answer"]
        # 目标 20 题/章
        assert sum(per_type.values()) == FINAL_REVIEW_QUESTIONS_PER_CHAPTER
        # 不含判断/填空/名词解释
        assert all(_bucket(item) in ("choice", "comprehensive", "short_answer") for item in chapter)


def test_final_review_reduces_chapter_when_comprehensive_insufficient() -> None:
    """引论场景:综合题仅 3 道——用尽综合、简答随之收窄，总题量减少但仍选>综>简。"""
    candidates = {
        1: (
            [_candidate(f"C1-Q{i:02d}", question_type="选择题") for i in range(1, 21)]
            + [_candidate(f"C1-S{i:02d}", question_type="简答题") for i in range(1, 11)]
            + [_candidate("C1-Z01", question_type="综合题"),
               _candidate("C1-Z02", question_type="综合题"),
               _candidate("C1-Z03", question_type="综合题")]
        ),
    }

    selected = assemble_balanced_final_review_questions(
        candidates,
        chapter_orders=(1,),
        questions_per_chapter=FINAL_REVIEW_QUESTIONS_PER_CHAPTER,
        random_seed=7,
    )

    counts = _type_counts(selected, candidates[1])
    assert counts["comprehensive"] == 3          # 综合用尽
    assert counts["short_answer"] == 2           # < 综合，min(4, 3-1)
    assert counts["choice"] == 10                # 选择保持目标
    assert counts["choice"] > counts["comprehensive"] > counts["short_answer"]
    assert len(selected) == 15                   # 总题量减少


def test_final_review_raises_only_when_chapter_has_no_candidates() -> None:
    with pytest.raises(FinalReviewPoolError) as caught:
        assemble_balanced_final_review_questions(
            {
                1: [_candidate("C1-J01", question_type="判断题")],  # 仅被排除类型
            },
            chapter_orders=(1,),
            questions_per_chapter=FINAL_REVIEW_QUESTIONS_PER_CHAPTER,
            random_seed=1,
        )

    assert caught.value.chapter_order == 1
    assert caught.value.requested == FINAL_REVIEW_QUESTIONS_PER_CHAPTER
    assert caught.value.available == 0


def _bucket(source_id: str) -> str | None:
    for marker, bucket in (
        ("选择", "choice"),
        ("综合", "comprehensive"),
        ("简答", "short_answer"),
    ):
        if marker in source_id or (marker in ("选择", "综合", "简答")):
            return bucket
    return None


def _type_counts(
    selected: list[str],
    chapter_candidates: list[QuestionCandidate],
) -> dict[str, int]:
    type_by_source = {c.source_id: c.question_type for c in chapter_candidates}
    counts = {"choice": 0, "comprehensive": 0, "short_answer": 0}
    for source_id in selected:
        qt = type_by_source.get(source_id, "")
        if "选择" in qt:
            counts["choice"] += 1
        elif "综合" in qt:
            counts["comprehensive"] += 1
        elif "简答" in qt:
            counts["short_answer"] += 1
    return counts