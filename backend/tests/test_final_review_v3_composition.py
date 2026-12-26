from __future__ import annotations

import hashlib
import json
import random
import time
from collections import Counter
from dataclasses import replace
from functools import cache
from pathlib import Path

import pytest
from openpyxl import load_workbook

from os_agent_system.modules.learning import final_review_diagnostic
from os_agent_system.modules.learning.domain import QuestionCandidate
from os_agent_system.modules.learning.final_review_diagnostic import (
    FinalReviewPoolError,
    _v3_content_version_identity,
    assemble_final_review_v3,
    assemble_final_review_v3_chapter_practice_questions,
)

CHAPTER_ORDERS = tuple(range(1, 9))
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ACTUAL_CANDIDATE_WORKBOOK = (
    PROJECT_ROOT
    / "outputs/20260912-q0387-hotfix/candidate"
    / "操作系统课程智能体_初学者原创全路径候选.xlsx"
)
ACTUAL_GOVERNANCE = (
    PROJECT_ROOT
    / "scripts/beginner_full_path/data/final-review-v3-governance.json"
)
ACTUAL_CANDIDATE_WORKBOOK_SHA256 = (
    "5da82d6e3e54e1fc70c5c3d7f495c1565f9f6967bd7c4561a5922fe496619a9a"
)
ACTUAL_GOVERNANCE_SHA256 = (
    "e61f6c7942117452806e6d9b5a6fe6d7a60139eb85a85c1f824065e04311d2e0"
)
ACTUAL_CHAPTER_ORDER = {
    "操作系统引论": 1,
    "进程与线程": 2,
    "处理机调度与死锁": 3,
    "内存管理基础": 4,
    "虚拟内存": 5,
    "输入/输出系统": 6,
    "文件系统": 7,
    "磁盘与文件系统可靠性": 8,
}


@cache
def actual_candidate_pools() -> dict[int, tuple[QuestionCandidate, ...]]:
    assert hashlib.sha256(ACTUAL_CANDIDATE_WORKBOOK.read_bytes()).hexdigest() == (
        ACTUAL_CANDIDATE_WORKBOOK_SHA256
    )
    governance_bytes = ACTUAL_GOVERNANCE.read_bytes()
    assert hashlib.sha256(governance_bytes).hexdigest() == ACTUAL_GOVERNANCE_SHA256
    bands = {
        record["question_id"]: record["review_difficulty_band"]
        for record in json.loads(governance_bytes)["records"]
    }
    workbook = load_workbook(
        ACTUAL_CANDIDATE_WORKBOOK,
        read_only=True,
        data_only=True,
    )
    try:
        def rows(sheet_name: str) -> dict[str, dict[str, object]]:
            worksheet = workbook[sheet_name]
            values = worksheet.iter_rows(values_only=True)
            headers = tuple(str(value or "") for value in next(values))
            return {
                str(row[0]): dict(zip(headers, row, strict=False))
                for row in values
                if row[0] is not None
            }

        questions = rows("题库")
        governance = rows("题目治理")
    finally:
        workbook.close()
    pools: dict[int, list[QuestionCandidate]] = {chapter: [] for chapter in CHAPTER_ORDERS}
    for question_id, band in bands.items():
        question = questions[question_id]
        governance_row = governance[question_id]
        assert governance_row["默认组卷资格"] == "是"
        chapter = ACTUAL_CHAPTER_ORDER[str(question["章节"])]
        pools[chapter].append(
            QuestionCandidate(
                source_id=question_id,
                question_type=str(question["题型"]),
                difficulty=str(question["难度"]),
                knowledge_point_source_ids=tuple(
                    item
                    for item in str(question["关联知识点ID"]).split(";")
                    if item
                ),
                duplicate_group=str(question["重复组"] or "").strip() or None,
                standardized_type=str(governance_row["标准题型"]),
                review_difficulty_band=str(band),
                source_type=str(question["来源类型"]),
            )
        )
    return {
        chapter: tuple(sorted(candidates, key=lambda candidate: candidate.source_id))
        for chapter, candidates in pools.items()
    }


def _candidate(
    source_id: str,
    *,
    standardized_type: str,
    band: str,
    source_type: str,
    duplicate_group: str | None = None,
) -> QuestionCandidate:
    return QuestionCandidate(
        source_id=source_id,
        question_type=standardized_type,
        difficulty=None,
        knowledge_point_source_ids=(f"KP-{source_id}",),
        duplicate_group=duplicate_group,
        standardized_type=standardized_type,
        review_difficulty_band=band,
        source_type=source_type,
    )


def chapter_practice_candidates() -> list[QuestionCandidate]:
    return [
        QuestionCandidate(
            source_id=f"P-{index:02}",
            question_type="任意题型",
            difficulty=("旧基础", "旧核心", "旧进阶")[index % 3],
            knowledge_point_source_ids=(f"KP-{index:02}",),
            duplicate_group=None,
            standardized_type="选择题",
            review_difficulty_band=("foundation", "core", "challenge")[index % 3],
            source_type="original",
        )
        for index in range(21)
    ]


def test_v3_chapter_practice_uses_bands_not_legacy_difficulty() -> None:
    candidates = chapter_practice_candidates()
    candidate_by_id = {candidate.source_id: candidate for candidate in candidates}
    rewritten_difficulty = [
        replace(candidate, difficulty="完全不同的旧难度")
        for candidate in candidates
    ]

    for seed in (0, 1, 4, 42, 211):
        selected = (
            final_review_diagnostic.assemble_final_review_v3_chapter_practice_questions(
                candidates,
                question_count=20,
                random_seed=seed,
            )
        )
        rewritten = (
            final_review_diagnostic.assemble_final_review_v3_chapter_practice_questions(
                rewritten_difficulty,
                question_count=20,
                random_seed=seed,
            )
        )
        assert selected == rewritten
        assert {
            candidate_by_id[source_id].review_difficulty_band
            for source_id in selected
        } == {"foundation", "core", "challenge"}


def test_v3_chapter_practice_rejects_duplicate_collapsed_band_capacity() -> None:
    candidates = chapter_practice_candidates()
    candidates = [
        replace(
            candidate,
            duplicate_group=(
                "foundation-duplicate"
                if index % 3 == 0 and index < 18
                else "foundation-unique"
                if index == 18
                else candidate.duplicate_group
            ),
        )
        for index, candidate in enumerate(candidates)
    ]

    capacities = final_review_diagnostic.final_review_v3_chapter_band_capacities(
        candidates
    )
    assert capacities["foundation"] == 2
    with pytest.raises(
        ValueError,
        match="final_review_v3_chapter_band_inventory_incomplete",
    ):
        final_review_diagnostic.assemble_final_review_v3_chapter_practice_questions(
            candidates,
            question_count=20,
            random_seed=42,
        )


def test_v3_chapter_practice_rejects_capacity_plus_one() -> None:
    candidates = chapter_practice_candidates()[:20]

    with pytest.raises(FinalReviewPoolError) as caught:
        final_review_diagnostic.assemble_final_review_v3_chapter_practice_questions(
            candidates,
            question_count=21,
            random_seed=42,
        )

    assert caught.value.requested == 21
    assert caught.value.available == 20


def test_v3_candidate_identity_binds_asset_readiness_without_mutation() -> None:
    pools = candidate_pools()
    original = _v3_content_version_identity(pools, CHAPTER_ORDERS)
    changed = {
        chapter: list(candidates) for chapter, candidates in pools.items()
    }
    changed[1][0] = replace(changed[1][0], asset_ready=False)

    assert _v3_content_version_identity(changed, CHAPTER_ORDERS) != original
    assert pools[1][0].asset_ready is True


def test_v3_chapter_practice_exhausts_core_then_prefers_weak_and_unseen() -> None:
    candidates = [
        QuestionCandidate(
            source_id=f"CORE-{index:02}",
            question_type="任意题型",
            difficulty="旧难度",
            knowledge_point_source_ids=(f"KP-CORE-{index:02}",),
            standardized_type="选择题",
            review_difficulty_band="core",
            source_type="original",
        )
        for index in range(17)
    ]
    candidates.extend(
        [
            QuestionCandidate(
                source_id="FOUNDATION-WEAK-UNSEEN",
                question_type="任意题型",
                difficulty="旧进阶",
                knowledge_point_source_ids=("KP-WEAK",),
                standardized_type="选择题",
                review_difficulty_band="foundation",
                source_type="original",
            ),
            QuestionCandidate(
                source_id="FOUNDATION-WEAK-ATTEMPTED",
                question_type="任意题型",
                difficulty="旧基础",
                knowledge_point_source_ids=("KP-WEAK",),
                standardized_type="选择题",
                review_difficulty_band="foundation",
                source_type="original",
            ),
            QuestionCandidate(
                source_id="FOUNDATION-NEUTRAL",
                question_type="任意题型",
                difficulty="旧核心",
                knowledge_point_source_ids=("KP-FOUNDATION",),
                standardized_type="选择题",
                review_difficulty_band="foundation",
                source_type="original",
            ),
            QuestionCandidate(
                source_id="CHALLENGE-UNSEEN",
                question_type="任意题型",
                difficulty="旧基础",
                knowledge_point_source_ids=("KP-CHALLENGE",),
                standardized_type="选择题",
                review_difficulty_band="challenge",
                source_type="original",
            ),
            QuestionCandidate(
                source_id="CHALLENGE-ATTEMPTED",
                question_type="任意题型",
                difficulty="旧进阶",
                knowledge_point_source_ids=("KP-CHALLENGE",),
                standardized_type="选择题",
                review_difficulty_band="challenge",
                source_type="original",
            ),
            QuestionCandidate(
                source_id="CHALLENGE-NEUTRAL",
                question_type="任意题型",
                difficulty="旧核心",
                knowledge_point_source_ids=("KP-CHALLENGE-2",),
                standardized_type="选择题",
                review_difficulty_band="challenge",
                source_type="original",
            ),
        ]
    )

    unseen_beats_attempted = False
    for seed in (0, 1, 4, 42, 211):
        selected = assemble_final_review_v3_chapter_practice_questions(
            candidates,
            question_count=20,
            random_seed=seed,
            preferred_knowledge_point_source_ids={"KP-WEAK"},
            attempted_source_ids={
                "FOUNDATION-WEAK-ATTEMPTED",
                "CHALLENGE-ATTEMPTED",
            },
        )
        assert {f"CORE-{index:02}" for index in range(17)} <= set(selected)
        assert selected[-1].startswith("FOUNDATION-WEAK")
        if "FOUNDATION-WEAK-ATTEMPTED" in selected[:3]:
            assert selected[-1] == "FOUNDATION-WEAK-UNSEEN"
            unseen_beats_attempted = True
    assert unseen_beats_attempted is True


def test_v3_chapter_practice_covers_an_unseen_standardized_type_before_capacity() -> None:
    candidates = [
        _candidate(
            f"CHOICE-{index:02}",
            standardized_type="选择题",
            band=("foundation", "core", "challenge")[index % 3],
            source_type="original",
        )
        for index in range(20)
    ]
    candidates.append(
        _candidate(
            "FILL-IN",
            standardized_type="填空题",
            band="foundation",
            source_type="original",
        )
    )

    selected = assemble_final_review_v3_chapter_practice_questions(
        candidates,
        question_count=20,
        random_seed=21,
    )

    assert "FILL-IN" in selected


def test_v3_integrated_chapter_selection_prioritizes_school_challenge_and_scarcity() -> None:
    pools = candidate_pools()
    for chapter, candidates in pools.items():
        pools[chapter] = [
            replace(
                candidate,
                source_type=(
                    "school_final_eligible"
                    if candidate.source_id == f"C{chapter}-O0-S"
                    else "original"
                ),
            )
            for candidate in candidates
            if chapter <= 4 or candidate.standardized_type != "综合题"
        ]
    pools[1] = [
        replace(candidate, source_type="school_final_eligible")
        if candidate.source_id == "C1-I-S"
        else candidate
        for candidate in pools[1]
    ]
    pools[2] = [
        candidate
        for candidate in pools[2]
        if candidate.source_id
        in {"C2-O0-S", "C2-O1-R", "C2-O2-R", "C2-E0-S", "C2-I-S"}
    ]

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=4,
    )

    assert {
        source_id for source_id in result.question_source_ids if "-I-" in source_id
    } == {"C1-I-S", "C2-I-S", "C3-I-S"}


def candidate_pools() -> dict[int, list[QuestionCandidate]]:
    pools: dict[int, list[QuestionCandidate]] = {}
    objective_types = ("选择题", "判断题", "填空题")
    for chapter in CHAPTER_ORDERS:
        candidates: list[QuestionCandidate] = []
        for index, standardized_type in enumerate(objective_types):
            candidates.extend(
                (
                    _candidate(
                        f"C{chapter}-O{index}-S",
                        standardized_type=standardized_type,
                        band=("core", "challenge", "foundation")[index],
                        source_type="school_final_eligible",
                    ),
                    _candidate(
                        f"C{chapter}-O{index}-R",
                        standardized_type=standardized_type,
                        band=("challenge", "core", "foundation")[index],
                        source_type="original",
                    ),
                )
            )
            if chapter == 1 and index == 0:
                candidates.append(
                    _candidate(
                        "C1-O0-S2",
                        standardized_type=standardized_type,
                        band="core",
                        source_type="school_final_eligible",
                    )
                )
        candidates.extend(
            (
                _candidate(
                    f"C{chapter}-E0-S",
                    standardized_type="名词解释题",
                    band="core",
                    source_type="school_final_eligible",
                ),
                _candidate(
                    f"C{chapter}-E0-R",
                    standardized_type="名词解释题",
                    band="challenge",
                    source_type="original",
                ),
                _candidate(
                    f"C{chapter}-E1-S",
                    standardized_type="简答题",
                    band="challenge",
                    source_type="school_final_eligible",
                ),
                _candidate(
                    f"C{chapter}-E1-R",
                    standardized_type="简答题",
                    band="core",
                    source_type="original",
                ),
                _candidate(
                    f"C{chapter}-I-S",
                    standardized_type="综合题",
                    band="challenge",
                    source_type="school_final_eligible",
                ),
                _candidate(
                    f"C{chapter}-I-R",
                    standardized_type="综合题",
                    band="core",
                    source_type="original",
                ),
            )
        )
        pools[chapter] = candidates
    return pools


def test_v3_composition_is_exact_and_stable() -> None:
    result = assemble_final_review_v3(
        candidate_pools(),
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )

    assert len(result.question_source_ids) == 24
    assert result.type_group_counts == {
        "objective": 16,
        "expression": 5,
        "integrated": 3,
    }
    assert result.estimated_minutes == 50
    assert result == assemble_final_review_v3(
        candidate_pools(),
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )


def test_v3_composition_enforces_chapter_type_band_source_and_group_contract() -> None:
    pools = candidate_pools()
    candidates_by_source_id = {
        candidate.source_id: candidate
        for candidates in pools.values()
        for candidate in candidates
    }
    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )
    selected = [candidates_by_source_id[source_id] for source_id in result.question_source_ids]
    chapter_counts = Counter(int(candidate.source_id[1]) for candidate in selected)

    assert chapter_counts == {chapter: 3 for chapter in CHAPTER_ORDERS}
    for chapter in CHAPTER_ORDERS:
        chapter_candidates = [
            candidate for candidate in selected if candidate.source_id.startswith(f"C{chapter}-")
        ]
        assert any(
            candidate.source_type == "school_final_eligible"
            for candidate in chapter_candidates
        )
    assert result.standardized_type_counts.keys() == {
        "选择题",
        "判断题",
        "填空题",
        "名词解释题",
        "简答题",
        "综合题",
    }
    assert max(result.standardized_type_counts.values()) <= 12
    assert set(result.review_band_counts) == {"foundation", "core", "challenge"}
    assert result.review_band_counts["core"] + result.review_band_counts["challenge"] >= 12
    duplicate_groups = [
        candidate.duplicate_group
        for candidate in selected
        if candidate.duplicate_group is not None
    ]
    assert len(duplicate_groups) == len(set(duplicate_groups))


def test_v3_composition_changes_selection_for_a_changed_seed() -> None:
    pools = candidate_pools()

    first = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )
    second = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=43,
    )

    assert first.question_source_ids != second.question_source_ids
    assert first.composition_digest != second.composition_digest
    assert second.type_group_counts == first.type_group_counts


def test_v3_composition_rejects_missing_integrated_inventory() -> None:
    pools = candidate_pools()
    for chapter in CHAPTER_ORDERS[2:]:
        pools[chapter] = [
            candidate
            for candidate in pools[chapter]
            if candidate.standardized_type != "综合题"
        ]

    with pytest.raises(FinalReviewPoolError) as caught:
        assemble_final_review_v3(
            pools,
            chapter_orders=CHAPTER_ORDERS,
            random_seed=42,
        )

    assert str(caught.value) == "final_review_question_pool_insufficient"
    assert caught.value.requested == 3
    assert caught.value.available == 2


def test_v3_composition_rejects_incomplete_scoreability() -> None:
    pools = candidate_pools()
    pools[1][0] = QuestionCandidate(
        source_id=pools[1][0].source_id,
        question_type=pools[1][0].question_type,
        difficulty=pools[1][0].difficulty,
        knowledge_point_source_ids=pools[1][0].knowledge_point_source_ids,
        standardized_type=None,
        review_difficulty_band=pools[1][0].review_difficulty_band,
        source_type=pools[1][0].source_type,
    )

    with pytest.raises(ValueError, match="final_review_scoreability_incomplete"):
        assemble_final_review_v3(
            pools,
            chapter_orders=CHAPTER_ORDERS,
            random_seed=42,
        )


def test_v3_recognizes_canonical_school_final_source_type_and_freezes_counts() -> None:
    pools = candidate_pools()
    for chapter in CHAPTER_ORDERS:
        pools[chapter] = [
            replace(candidate, source_type="本校期末真题")
            if candidate.source_type == "school_final_eligible"
            else candidate
            for candidate in pools[chapter]
        ]

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )

    for mapping, key in (
        (result.type_group_counts, "objective"),
        (result.standardized_type_counts, "选择题"),
        (result.review_band_counts, "foundation"),
    ):
        with pytest.raises(TypeError):
            mapping[key] = 0  # type: ignore[index]
    assert result.type_group_counts == {"objective": 16, "expression": 5, "integrated": 3}


@pytest.mark.parametrize("mutation", ("missing", "extra"))
def test_v3_composition_rejects_an_inexact_chapter_scope(mutation: str) -> None:
    pools = candidate_pools()
    if mutation == "missing":
        pools.pop(8)
    else:
        pools[9] = []

    with pytest.raises(ValueError, match="final_review_chapter_scope_incomplete"):
        assemble_final_review_v3(
            pools,
            chapter_orders=CHAPTER_ORDERS,
            random_seed=42,
        )


def test_v3_digest_binds_unselected_candidate_chapter_membership() -> None:
    original = candidate_pools()
    moved = candidate_pools()
    unused = moved[1].pop()
    moved[2].append(unused)

    original_result = assemble_final_review_v3(
        original,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )
    moved_result = assemble_final_review_v3(
        moved,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )

    assert unused.source_id not in original_result.question_source_ids
    assert unused.source_id not in moved_result.question_source_ids
    assert original_result.composition_digest != moved_result.composition_digest


def test_v3_prefers_a_weak_foundation_configuration_when_it_is_feasible() -> None:
    pools = candidate_pools()
    weak_candidate = replace(
        pools[1][0],
        source_id="C1-WEAK-FOUNDATION",
        standardized_type="选择题",
        question_type="选择题",
        review_difficulty_band="foundation",
        knowledge_point_source_ids=("KP-WEAK",),
        source_type="school_final_eligible",
    )
    pools[1].append(weak_candidate)

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
        preferred_knowledge_point_source_ids={"KP-WEAK"},
    )

    assert weak_candidate.source_id in result.question_source_ids


def test_v3_search_finds_a_witness_beyond_integrated_duplicate_dead_end() -> None:
    pools = candidate_pools()
    for chapter in (1, 2, 3):
        pools[chapter] = [
            replace(candidate, duplicate_group="integrated-dead-end")
            if candidate.source_id == f"C{chapter}-I-S"
            else candidate
            for candidate in pools[chapter]
            if candidate.source_id != f"C{chapter}-I-R"
        ]

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )

    assert result.type_group_counts["integrated"] == 3
    assert sum(source_id.endswith("-I-S") for source_id in result.question_source_ids) == 3


def test_v3_search_preserves_a_school_final_required_by_a_later_chapter() -> None:
    pools = candidate_pools()
    pools[1] = [
        replace(candidate, duplicate_group="school-final-critical")
        if candidate.source_id == "C1-O0-S"
        else candidate
        for candidate in pools[1]
    ]
    pools[2] = [
        replace(
            candidate,
            duplicate_group="school-final-critical",
        )
        if candidate.source_id == "C2-O0-S"
        else replace(candidate, source_type="original")
        for candidate in pools[2]
    ]

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )

    assert "C2-O0-S" in result.question_source_ids
    assert "C1-O0-S" not in result.question_source_ids


def test_v3_search_preserves_the_only_remaining_rare_type() -> None:
    pools = candidate_pools()
    for chapter in CHAPTER_ORDERS:
        pools[chapter] = [
            replace(candidate, duplicate_group="rare-fill-critical")
            if candidate.source_id == "C8-O2-S"
            else candidate
            for candidate in pools[chapter]
            if candidate.standardized_type != "填空题" or candidate.source_id == "C8-O2-S"
        ]

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )

    assert "C8-O2-S" in result.question_source_ids


def test_v3_search_avoids_global_duplicate_group_dead_end() -> None:
    pools = candidate_pools()
    for chapter in (4, 5, 6, 7, 8):
        pools[chapter] = [
            candidate
            for candidate in pools[chapter]
            if candidate.standardized_type != "综合题"
        ]
    pools[1] = [
        replace(candidate, duplicate_group="global-critical")
        if candidate.source_id == "C1-O0-S"
        else candidate
        for candidate in pools[1]
    ]
    pools[3] = [
        replace(candidate, duplicate_group="global-critical")
        if candidate.source_id == "C3-I-S"
        else candidate
        for candidate in pools[3]
        if candidate.source_id != "C3-I-R"
    ]

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )

    assert "C3-I-S" in result.question_source_ids
    assert "C1-O0-S" not in result.question_source_ids


def test_v3_globally_prioritizes_school_finals_before_weak_point_coverage() -> None:
    pools = {
        chapter: [replace(candidate, source_type="original") for candidate in candidates]
        for chapter, candidates in candidate_pools().items()
    }
    school_ids = {
        "C1-O0-S",
        "C2-O0-S",
        "C3-O0-S",
        "C3-O1-S",
        "C4-O0-S",
        "C5-O0-S",
        "C6-O0-S",
        "C7-O0-S",
        "C8-O0-S",
    }
    for chapter, candidates in pools.items():
        pools[chapter] = [
            replace(
                candidate,
                source_type=(
                    "school_final_eligible"
                    if candidate.source_id in school_ids
                    else "original"
                ),
                duplicate_group=(
                    "school-first-tradeoff"
                    if candidate.source_id == "C2-O0-S"
                    else candidate.duplicate_group
                ),
            )
            for candidate in candidates
        ]
    pools[1] = [
        replace(
            candidate,
            source_id="C1-WEAK-ORIGINAL",
            knowledge_point_source_ids=("KP-WEAK",),
            duplicate_group="school-first-tradeoff",
        )
        if candidate.source_id == "C1-O0-R"
        else candidate
        for candidate in pools[1]
    ]
    candidates_by_source_id = {
        candidate.source_id: candidate
        for candidates in pools.values()
        for candidate in candidates
    }

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
        preferred_knowledge_point_source_ids={"KP-WEAK"},
    )
    selected = [candidates_by_source_id[source_id] for source_id in result.question_source_ids]

    assert sum(candidate.source_type == "school_final_eligible" for candidate in selected) == 9
    assert "C1-WEAK-ORIGINAL" not in result.question_source_ids


def test_v3_seed_16_uses_canonical_rank_order_not_locally_sorted_ranks() -> None:
    pools = candidate_pools()
    pools[1] = [
        replace(candidate, source_id="C1-O0-X")
        if candidate.source_id == "C1-O0-S2"
        else candidate
        for candidate in pools[1]
    ]
    pools[1].append(
        replace(
            pools[1][0],
            source_id="C1-O0-Y",
            standardized_type="选择题",
            question_type="选择题",
            review_difficulty_band="core",
            source_type="school_final_eligible",
        )
    )
    source_ids = sorted(
        candidate.source_id for candidates in pools.values() for candidate in candidates
    )
    shuffled_ids = source_ids[:]
    random.Random(16).shuffle(shuffled_ids)
    ranks = {source_id: index for index, source_id in enumerate(shuffled_ids)}
    local_x = tuple(sorted((ranks["C1-O0-X"], ranks["C1-O0-Y"], 0)))
    local_y = tuple(sorted((ranks["C1-O0-Y"], ranks["C1-O0-X"], 1)))
    canonical_x = (ranks["C1-O0-X"], ranks["C1-O0-Y"], 0)
    canonical_y = (ranks["C1-O0-Y"], ranks["C1-O0-X"], 1)

    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=16,
    )

    assert local_x != local_y
    assert canonical_y != canonical_x
    assert "C1-O0-X" in result.question_source_ids
    assert "C1-O0-Y" not in result.question_source_ids


def test_v3_real_corpus_seed_42_is_exact_and_completes_within_hard_ceiling() -> None:
    pools = {
        chapter: list(candidates)
        for chapter, candidates in actual_candidate_pools().items()
    }

    started_at = time.perf_counter()
    result = assemble_final_review_v3(
        pools,
        chapter_orders=CHAPTER_ORDERS,
        random_seed=42,
    )
    elapsed_seconds = time.perf_counter() - started_at

    assert len(result.question_source_ids) == 24
    assert result.type_group_counts == {
        "objective": 16,
        "expression": 5,
        "integrated": 3,
    }
    assert elapsed_seconds <= 5.0


def test_v3_real_corpus_multi_seed_contract_and_representative_timing() -> None:
    pools = actual_candidate_pools()
    assert tuple(len(pools[chapter]) for chapter in CHAPTER_ORDERS) == (
        35,
        50,
        54,
        45,
        32,
        28,
        45,
        24,
    )
    candidates_by_source_id = {
        candidate.source_id: candidate
        for candidates in pools.values()
        for candidate in candidates
    }
    chapter_by_source_id = {
        candidate.source_id: chapter
        for chapter, candidates in pools.items()
        for candidate in candidates
    }
    elapsed_seconds: list[float] = []
    for seed in (0, 1, 42, 43, 101, 211, 377, 991, 20260901, 20260902):
        started_at = time.perf_counter()
        result = assemble_final_review_v3(
            {chapter: list(candidates) for chapter, candidates in pools.items()},
            chapter_orders=CHAPTER_ORDERS,
            random_seed=seed,
        )
        elapsed_seconds.append(time.perf_counter() - started_at)
        selected = [
            candidates_by_source_id[source_id]
            for source_id in result.question_source_ids
        ]
        assert len(selected) == 24
        assert result.type_group_counts == {
            "objective": 16,
            "expression": 5,
            "integrated": 3,
        }
        assert set(result.standardized_type_counts) == {
            "选择题",
            "判断题",
            "填空题",
            "名词解释题",
            "简答题",
            "综合题",
        }
        assert max(result.standardized_type_counts.values()) <= 12
        assert set(result.review_band_counts) == {
            "foundation",
            "core",
            "challenge",
        }
        assert result.review_band_counts["core"] + result.review_band_counts["challenge"] >= 12
        assert Counter(
            chapter_by_source_id[candidate.source_id] for candidate in selected
        ) == {chapter: 3 for chapter in CHAPTER_ORDERS}
        assert all(
            any(
                candidate.source_type == "本校期末真题"
                and chapter_by_source_id[candidate.source_id] == chapter
                for candidate in selected
            )
            for chapter in CHAPTER_ORDERS
        )
        duplicate_groups = [
            candidate.duplicate_group
            for candidate in selected
            if candidate.duplicate_group is not None
        ]
        assert len(duplicate_groups) == len(set(duplicate_groups))
    assert max(elapsed_seconds) <= 2.0
