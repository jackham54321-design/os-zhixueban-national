from __future__ import annotations

import hashlib
import json
import math
import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from types import MappingProxyType

from os_agent_system.modules.learning.domain import (
    QuestionCandidate,
    question_candidate_capacity,
)

FINAL_REVIEW_DIAGNOSTIC_STAGE_SOURCE_ID = "FINAL-REVIEW"
FINAL_REVIEW_CHAPTER_PRACTICE_PREFIX = "FINAL-REVIEW-CHAPTER-"
FINAL_REVIEW_BLUEPRINT_SOURCE_ID = "FINAL-REVIEW-V2"
FINAL_REVIEW_ALGORITHM_VERSION = "final-review-v2"
# 期末每章目标题量:15~30 区间内取 20(选择题 > 综合题 > 简答题 = 5:3:2 相对权重)。
# 综合题不足时用尽该类型、该章总题量随之减少，仍保持 选择 > 综合 > 简答。
FINAL_REVIEW_QUESTIONS_PER_CHAPTER = 20
FINAL_REVIEW_PASS_LINE = 0.6
_FINAL_REVIEW_TYPE_SHARES = {
    "choice": 0.5,
    "comprehensive": 0.3,
    "short_answer": 0.2,
}

FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID = "FINAL-REVIEW-V3"
FINAL_REVIEW_V3_CHAPTER_BLUEPRINT_SOURCE_ID = "FINAL-REVIEW-CHAPTER-V3"
FINAL_REVIEW_V3_ALGORITHM_VERSION = "final-review-v3"
FINAL_REVIEW_V3_TYPE_GROUP_TARGETS = {
    "objective": 16,
    "expression": 5,
    "integrated": 3,
}
_FINAL_REVIEW_V3_STANDARDIZED_TYPE_GROUPS = {
    "选择题": "objective",
    "判断题": "objective",
    "填空题": "objective",
    "名词解释题": "expression",
    "简答题": "expression",
    "综合题": "integrated",
}
_FINAL_REVIEW_V3_REVIEW_BANDS = {"foundation", "core", "challenge"}
_FINAL_REVIEW_V3_SCHOOL_FINAL_SOURCE_TYPES = {
    "school_final_eligible",
    "school_final",
    "school-final",
    "school final",
    "本校期末真题",
    "学校期末题",
    "学校期末",
}


@dataclass(frozen=True)
class FinalReviewComposition:
    question_source_ids: tuple[str, ...]
    type_group_counts: Mapping[str, int]
    standardized_type_counts: Mapping[str, int]
    review_band_counts: Mapping[str, int]
    estimated_minutes: int
    composition_digest: str


class FinalReviewCompositionError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def final_review_v3_composition_digest(
    *,
    content_version_identity: Mapping[str, str],
    question_source_ids: Sequence[str],
    random_seed: int,
    review_band_counts: Mapping[str, int],
    standardized_type_counts: Mapping[str, int],
    type_group_counts: Mapping[str, int],
) -> str:
    digest_payload = {
        "algorithm_version": FINAL_REVIEW_V3_ALGORITHM_VERSION,
        "content_version_identity": dict(content_version_identity),
        "question_source_ids": list(question_source_ids),
        "random_seed": random_seed,
        "review_band_counts": dict(review_band_counts),
        "standardized_type_counts": dict(standardized_type_counts),
        "type_group_counts": dict(type_group_counts),
    }
    return hashlib.sha256(
        json.dumps(
            digest_payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class FinalReviewPoolError(ValueError):
    chapter_order: int
    requested: int
    available: int

    def __str__(self) -> str:
        return "final_review_question_pool_insufficient"


def _final_review_bucket(question_type: str) -> str | None:
    """期末只考三种题型:选择题 / 综合题(计算) / 简答题。

    判断题、填空题、名词解释题等一律排除。
    """
    normalized = question_type.strip()
    if "选择" in normalized:
        return "choice"
    if "综合" in normalized:
        return "comprehensive"
    if "简答" in normalized:
        return "short_answer"
    return None


def _bucket_pool(
    candidates: list[QuestionCandidate],
    bucket: str,
    used_duplicate_groups: set[str],
) -> list[QuestionCandidate]:
    return [
        candidate
        for candidate in candidates
        if candidate.asset_ready
        and _final_review_bucket(candidate.question_type) == bucket
        and (
            candidate.duplicate_group is None
            or candidate.duplicate_group not in used_duplicate_groups
        )
    ]


def _pick_from_pool(
    candidates: list[QuestionCandidate],
    count: int,
    seed: int,
) -> tuple[list[str], set[str]]:
    """确定性抽取 count 题，偏好「核心」难度，跨章去重重用 duplicate_group。"""
    if count <= 0:
        return [], set()
    ordered = sorted(candidates, key=lambda candidate: candidate.source_id)
    rng = random.Random(seed)
    shuffled = ordered[:]
    rng.shuffle(shuffled)
    # 稳定排序:核心难度优先(既定的 final-review 偏好)，同档维持随机序
    ranked = sorted(
        shuffled,
        key=lambda candidate: 0 if candidate.difficulty == "核心" else 1,
    )
    chosen: list[str] = []
    used_groups: set[str] = set()
    for candidate in ranked:
        if len(chosen) >= count:
            break
        if (
            candidate.duplicate_group is not None
            and candidate.duplicate_group in used_groups
        ):
            continue
        chosen.append(candidate.source_id)
        if candidate.duplicate_group is not None:
            used_groups.add(candidate.duplicate_group)
    return chosen, used_groups


def assemble_chapter_practice_questions(
    candidates: list[QuestionCandidate],
    *,
    question_count: int,
    random_seed: int,
) -> list[str]:
    """按章无重复组卷,有库存的基础/核心/进阶各至少选择一题。"""
    if question_count < 20:
        raise ValueError("question_count must be at least 20")
    usable = [candidate for candidate in candidates if candidate.asset_ready]
    capacity = len(
        {
            candidate.duplicate_group or f"question:{candidate.source_id}"
            for candidate in usable
        }
    )
    if capacity < question_count:
        raise FinalReviewPoolError(
            chapter_order=0,
            requested=question_count,
            available=capacity,
        )
    selected: list[str] = []
    selected_groups: set[str] = set()
    for index, difficulty in enumerate(("基础", "核心", "进阶"), start=1):
        pool = [
            candidate
            for candidate in usable
            if candidate.difficulty == difficulty
            and (
                candidate.duplicate_group is None
                or candidate.duplicate_group not in selected_groups
            )
        ]
        picked, groups = _pick_from_pool(pool, 1, random_seed + index)
        if picked:
            selected.extend(picked)
            selected_groups.update(groups)
    remaining_pool = [
        candidate
        for candidate in usable
        if candidate.source_id not in set(selected)
        and (
            candidate.duplicate_group is None
            or candidate.duplicate_group not in selected_groups
        )
    ]
    picked, _ = _pick_from_pool(
        remaining_pool,
        question_count - len(selected),
        random_seed + 97,
    )
    selected.extend(picked)
    if len(selected) != question_count:
        raise FinalReviewPoolError(
            chapter_order=0,
            requested=question_count,
            available=len(selected),
        )
    return selected


def final_review_v3_chapter_band_capacities(
    candidates: list[QuestionCandidate],
) -> dict[str, int]:
    return {
        band: question_candidate_capacity(
            [
                candidate
                for candidate in candidates
                if candidate.review_difficulty_band == band
            ]
        )
        for band in ("foundation", "core", "challenge")
    }


def _v3_chapter_practice_order(
    candidates: list[QuestionCandidate],
    random_seed: int,
) -> list[QuestionCandidate]:
    ordered = sorted(candidates, key=lambda candidate: candidate.source_id)
    random.Random(random_seed).shuffle(ordered)
    return ordered


def assemble_final_review_v3_chapter_practice_questions(
    candidates: list[QuestionCandidate],
    *,
    question_count: int,
    random_seed: int,
    excluded_source_ids: set[str] | None = None,
    preferred_knowledge_point_source_ids: set[str] | None = None,
    attempted_source_ids: set[str] | None = None,
) -> list[str]:
    if question_count < 20:
        raise ValueError("question_count must be at least 20")
    excluded_ids = excluded_source_ids or set()
    weak_knowledge_point_ids = preferred_knowledge_point_source_ids or set()
    attempted_ids = attempted_source_ids or set()
    usable = [
        candidate
        for candidate in candidates
        if candidate.asset_ready and candidate.source_id not in excluded_ids
    ]
    band_capacities = final_review_v3_chapter_band_capacities(usable)
    if min(band_capacities.values()) < 3:
        raise FinalReviewCompositionError(
            "final_review_v3_chapter_band_inventory_incomplete"
        )
    capacity = question_candidate_capacity(usable)
    if capacity < question_count:
        raise FinalReviewPoolError(
            chapter_order=0,
            requested=question_count,
            available=capacity,
        )

    selected: list[QuestionCandidate] = []
    selected_source_ids: set[str] = set()
    used_duplicate_groups: set[str] = set()
    for index, band in enumerate(("foundation", "core", "challenge"), start=1):
        candidate = next(
            (
                item
                for item in _v3_chapter_practice_order(usable, random_seed + index)
                if item.review_difficulty_band == band
                and (
                    item.duplicate_group is None
                    or item.duplicate_group not in used_duplicate_groups
                )
            ),
            None,
        )
        if candidate is None:
            raise FinalReviewCompositionError(
                "final_review_v3_chapter_band_inventory_incomplete"
            )
        selected.append(candidate)
        selected_source_ids.add(candidate.source_id)
        if candidate.duplicate_group is not None:
            used_duplicate_groups.add(candidate.duplicate_group)

    random_order = _v3_chapter_practice_order(usable, random_seed + 97)
    random_rank = {
        candidate.source_id: index for index, candidate in enumerate(random_order)
    }
    selected_standardized_types = {
        (candidate.standardized_type or "").strip() for candidate in selected
    }
    while len(selected) < question_count:
        remaining_candidates = [
            candidate
            for candidate in random_order
            if candidate.source_id not in selected_source_ids
            and (
                candidate.duplicate_group is None
                or candidate.duplicate_group not in used_duplicate_groups
            )
        ]
        if not remaining_candidates:
            break
        candidate = min(
            remaining_candidates,
            key=lambda item: (
                not bool(
                    (item.standardized_type or "").strip()
                    and (item.standardized_type or "").strip()
                    not in selected_standardized_types
                ),
                item.review_difficulty_band != "core",
                not bool(
                    set(item.knowledge_point_source_ids) & weak_knowledge_point_ids
                ),
                item.source_id in attempted_ids,
                random_rank[item.source_id],
                item.source_id,
            ),
        )
        selected.append(candidate)
        selected_source_ids.add(candidate.source_id)
        selected_standardized_types.add((candidate.standardized_type or "").strip())
        if candidate.duplicate_group is not None:
            used_duplicate_groups.add(candidate.duplicate_group)
    if len(selected) != question_count:
        raise FinalReviewPoolError(
            chapter_order=0,
            requested=question_count,
            available=len(selected),
        )
    return [candidate.source_id for candidate in selected]


def assemble_balanced_final_review_questions(
    candidates_by_chapter: dict[int, list[QuestionCandidate]],
    *,
    chapter_orders: tuple[int, ...],
    questions_per_chapter: int,
    random_seed: int,
) -> list[str]:
    if questions_per_chapter <= 0:
        raise ValueError("questions_per_chapter must be positive")
    target_choice = round(
        questions_per_chapter * _FINAL_REVIEW_TYPE_SHARES["choice"]
    )
    target_comprehensive = round(
        questions_per_chapter * _FINAL_REVIEW_TYPE_SHARES["comprehensive"]
    )
    target_short_answer = round(
        questions_per_chapter * _FINAL_REVIEW_TYPE_SHARES["short_answer"]
    )

    selected: list[str] = []
    used_duplicate_groups: set[str] = set()
    for chapter_order in chapter_orders:
        candidates = candidates_by_chapter.get(chapter_order, [])
        choice_pool = _bucket_pool(candidates, "choice", used_duplicate_groups)
        comprehensive_pool = _bucket_pool(
            candidates, "comprehensive", used_duplicate_groups
        )
        short_answer_pool = _bucket_pool(
            candidates, "short_answer", used_duplicate_groups
        )
        if not (choice_pool or comprehensive_pool or short_answer_pool):
            raise FinalReviewPoolError(
                chapter_order=chapter_order,
                requested=questions_per_chapter,
                available=0,
            )

        take_comprehensive = min(target_comprehensive, len(comprehensive_pool))
        take_short_answer = 0
        if take_comprehensive > 0:
            take_short_answer = min(
                target_short_answer,
                len(short_answer_pool),
                take_comprehensive - 1,
            )
        take_choice = min(target_choice, len(choice_pool))
        # 严格保证 选择 > 综合 > 简答(选择充足为常态;极端情况收敛)
        if take_choice <= take_comprehensive:
            take_comprehensive = max(0, take_choice - 1)
            take_short_answer = (
                min(take_short_answer, max(0, take_comprehensive - 1))
                if take_comprehensive > 0
                else 0
            )

        choice_ids, choice_groups = _pick_from_pool(
            choice_pool,
            take_choice,
            random_seed + chapter_order * 31 + 1,
        )
        comprehensive_ids, comprehensive_groups = _pick_from_pool(
            comprehensive_pool,
            take_comprehensive,
            random_seed + chapter_order * 31 + 2,
        )
        short_answer_ids, short_answer_groups = _pick_from_pool(
            short_answer_pool,
            take_short_answer,
            random_seed + chapter_order * 31 + 3,
        )
        used_duplicate_groups.update(
            choice_groups | comprehensive_groups | short_answer_groups
        )
        selected.extend(choice_ids + comprehensive_ids + short_answer_ids)
    return selected


def final_review_v3_type_group(
    standardized_type: str | None,
) -> str:
    """The sole canonical standardized-type grouping for V3 composition and score evidence."""
    standardized_type = (standardized_type or "").strip()
    try:
        return _FINAL_REVIEW_V3_STANDARDIZED_TYPE_GROUPS[standardized_type]
    except KeyError as error:
        raise FinalReviewCompositionError(
            "final_review_scoreability_incomplete"
        ) from error


def _v3_type_group(candidate: QuestionCandidate) -> str:
    return final_review_v3_type_group(candidate.standardized_type)


def _v3_validate_candidates(
    candidates_by_chapter: dict[int, list[QuestionCandidate]],
    chapter_orders: tuple[int, ...],
) -> dict[int, list[QuestionCandidate]]:
    normalized: dict[int, list[QuestionCandidate]] = {}
    source_ids: set[str] = set()
    for chapter_order in chapter_orders:
        candidates: list[QuestionCandidate] = []
        for candidate in candidates_by_chapter.get(chapter_order, []):
            if not candidate.asset_ready:
                continue
            if candidate.source_id in source_ids:
                raise FinalReviewCompositionError("final_review_duplicate_source_id")
            source_ids.add(candidate.source_id)
            if (
                not (candidate.review_difficulty_band or "").strip()
                or candidate.review_difficulty_band
                not in _FINAL_REVIEW_V3_REVIEW_BANDS
                or not (candidate.source_type or "").strip()
            ):
                raise FinalReviewCompositionError(
                    "final_review_scoreability_incomplete"
                )
            _v3_type_group(candidate)
            candidates.append(candidate)
        normalized[chapter_order] = candidates
    return normalized


def _v3_is_school_final(candidate: QuestionCandidate) -> bool:
    return (candidate.source_type or "").strip().casefold() in (
        source_type.casefold()
        for source_type in _FINAL_REVIEW_V3_SCHOOL_FINAL_SOURCE_TYPES
    )


@dataclass(frozen=True)
class _V3ChapterConfiguration:
    chapter_order: int
    candidates: tuple[QuestionCandidate, ...]
    third_group: str

    @property
    def duplicate_groups(self) -> frozenset[str]:
        return frozenset(
            candidate.duplicate_group
            for candidate in self.candidates
            if candidate.duplicate_group is not None
        )

    @property
    def standardized_type_counts(self) -> Counter[str]:
        return Counter(
            candidate.standardized_type or "" for candidate in self.candidates
        )

    @property
    def review_band_counts(self) -> Counter[str]:
        return Counter(
            candidate.review_difficulty_band or "" for candidate in self.candidates
        )


@dataclass(frozen=True)
class _V3ConfigurationDescriptor:
    configuration: _V3ChapterConfiguration
    integrated_count: int
    cross_chapter_duplicate_groups: frozenset[str]
    objective_type_counts: tuple[int, int, int]
    standardized_type_mask: int
    review_band_mask: int
    foundation_count: int
    school_final_count: int
    weak_point_count: int
    high_band_count: int
    random_rank_key: tuple[int, int, int]
    source_id_key: tuple[str, str, str]


@dataclass(frozen=True)
class _V3CompositionPath:
    score: tuple[int, int, int]
    integrated_chapter_priority: tuple[tuple[int, int, int, int], ...]
    random_rank_key: tuple[int, ...]
    source_id_key: tuple[str, ...]
    configurations: tuple[_V3ChapterConfiguration, ...]


def _v3_chapter_configurations(
    chapter_order: int,
    candidates: list[QuestionCandidate],
) -> list[_V3ChapterConfiguration]:
    objectives = [
        candidate for candidate in candidates if _v3_type_group(candidate) == "objective"
    ]
    configurations: list[_V3ChapterConfiguration] = []
    for objective_pair in combinations(objectives, 2):
        for third_group in ("expression", "integrated"):
            for third in candidates:
                if _v3_type_group(third) != third_group:
                    continue
                selected = (*objective_pair, third)
                groups = [
                    candidate.duplicate_group
                    for candidate in selected
                    if candidate.duplicate_group is not None
                ]
                if len(groups) != len(set(groups)) or not any(
                    _v3_is_school_final(candidate) for candidate in selected
                ):
                    continue
                configurations.append(
                    _V3ChapterConfiguration(
                        chapter_order=chapter_order,
                        candidates=tuple(
                            sorted(selected, key=lambda candidate: candidate.source_id)
                        ),
                        third_group=third_group,
                    )
                )
    return configurations


def _v3_content_version_identity(
    candidates_by_chapter: dict[int, list[QuestionCandidate]],
    chapter_orders: tuple[int, ...],
) -> dict[str, str]:
    candidate_identity = {
        "chapter_orders": chapter_orders,
        "chapters": [
            {
                "chapter_order": chapter_order,
                "candidates": [
                    {
                        "asset_ready": candidate.asset_ready,
                        "duplicate_group": candidate.duplicate_group,
                        "knowledge_point_source_ids": candidate.knowledge_point_source_ids,
                        "review_difficulty_band": candidate.review_difficulty_band,
                        "source_id": candidate.source_id,
                        "source_type": candidate.source_type,
                        "standardized_type": candidate.standardized_type,
                    }
                    for candidate in sorted(
                        candidates_by_chapter[chapter_order],
                        key=lambda candidate: candidate.source_id,
                    )
                ],
            }
            for chapter_order in chapter_orders
        ],
    }
    return {
        "blueprint_source_id": FINAL_REVIEW_V3_BLUEPRINT_SOURCE_ID,
        "candidate_pool_sha256": hashlib.sha256(
            json.dumps(
                candidate_identity,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest(),
    }


def assemble_final_review_v3(
    candidates_by_chapter: dict[int, list[QuestionCandidate]],
    *,
    chapter_orders: tuple[int, ...],
    random_seed: int,
    preferred_knowledge_point_source_ids: set[str] | None = None,
) -> FinalReviewComposition:
    if (
        len(chapter_orders) != 8
        or len(set(chapter_orders)) != 8
        or set(candidates_by_chapter) != set(chapter_orders)
    ):
        raise FinalReviewCompositionError("final_review_chapter_scope_incomplete")

    candidates_by_chapter = _v3_validate_candidates(
        candidates_by_chapter,
        chapter_orders,
    )
    preferred_ids = preferred_knowledge_point_source_ids or set()
    all_candidates = [
        candidate for candidates in candidates_by_chapter.values() for candidate in candidates
    ]
    shuffled = sorted(all_candidates, key=lambda candidate: candidate.source_id)
    random.Random(random_seed).shuffle(shuffled)
    random_ranks = {
        candidate.source_id: rank for rank, candidate in enumerate(shuffled)
    }
    integrated_chapters = [
        chapter_order
        for chapter_order in chapter_orders
        if any(
            _v3_type_group(candidate) == "integrated"
            for candidate in candidates_by_chapter[chapter_order]
        )
    ]
    if len(integrated_chapters) < FINAL_REVIEW_V3_TYPE_GROUP_TARGETS["integrated"]:
        raise FinalReviewPoolError(
            chapter_order=0,
            requested=FINAL_REVIEW_V3_TYPE_GROUP_TARGETS["integrated"],
            available=len(integrated_chapters),
        )
    integrated_chapter_priorities = {
        chapter_order: (
            -int(
                any(
                    _v3_is_school_final(candidate)
                    for candidate in candidates_by_chapter[chapter_order]
                    if _v3_type_group(candidate) == "integrated"
                )
            ),
            -int(
                any(
                    candidate.review_difficulty_band == "challenge"
                    for candidate in candidates_by_chapter[chapter_order]
                    if _v3_type_group(candidate) == "integrated"
                )
            ),
            question_candidate_capacity(candidates_by_chapter[chapter_order]),
            chapter_order,
        )
        for chapter_order in integrated_chapters
    }
    duplicate_group_frequency = Counter(
        candidate.duplicate_group
        for candidate in all_candidates
        if candidate.duplicate_group is not None
    )
    cross_chapter_duplicate_groups = {
        group for group, count in duplicate_group_frequency.items() if count > 1
    }
    canonical_expected_types = {
        "选择题",
        "判断题",
        "填空题",
        "名词解释题",
        "简答题",
        "综合题",
    }
    standardized_type_order = tuple(sorted(canonical_expected_types))
    standardized_type_bits = {
        standardized_type: 1 << index
        for index, standardized_type in enumerate(standardized_type_order)
    }
    review_band_order = tuple(sorted(_FINAL_REVIEW_V3_REVIEW_BANDS))
    review_band_bits = {
        review_band: 1 << index for index, review_band in enumerate(review_band_order)
    }
    objective_standardized_type_order = ("选择题", "判断题", "填空题")
    expected_standardized_type_mask = (1 << len(standardized_type_order)) - 1
    expected_review_band_mask = (1 << len(review_band_order)) - 1

    def descriptor_for(
        configuration: _V3ChapterConfiguration,
    ) -> _V3ConfigurationDescriptor:
        candidates = configuration.candidates
        standardized_types = tuple(candidate.standardized_type or "" for candidate in candidates)
        review_bands = tuple(candidate.review_difficulty_band or "" for candidate in candidates)
        return _V3ConfigurationDescriptor(
            configuration=configuration,
            integrated_count=int(configuration.third_group == "integrated"),
            cross_chapter_duplicate_groups=(
                configuration.duplicate_groups & cross_chapter_duplicate_groups
            ),
            objective_type_counts=(
                standardized_types.count(objective_standardized_type_order[0]),
                standardized_types.count(objective_standardized_type_order[1]),
                standardized_types.count(objective_standardized_type_order[2]),
            ),
            standardized_type_mask=sum(
                standardized_type_bits[standardized_type]
                for standardized_type in set(standardized_types)
            ),
            review_band_mask=sum(
                review_band_bits[review_band] for review_band in set(review_bands)
            ),
            foundation_count=review_bands.count("foundation"),
            school_final_count=sum(
                _v3_is_school_final(candidate) for candidate in candidates
            ),
            weak_point_count=sum(
                bool(set(candidate.knowledge_point_source_ids) & preferred_ids)
                for candidate in candidates
            ),
            high_band_count=sum(
                review_band in {"core", "challenge"} for review_band in review_bands
            ),
            random_rank_key=(
                random_ranks[candidates[0].source_id],
                random_ranks[candidates[1].source_id],
                random_ranks[candidates[2].source_id],
            ),
            source_id_key=(
                candidates[0].source_id,
                candidates[1].source_id,
                candidates[2].source_id,
            ),
        )

    def descriptor_is_better(
        candidate: _V3ConfigurationDescriptor,
        previous: _V3ConfigurationDescriptor,
    ) -> bool:
        candidate_score = (
            candidate.school_final_count,
            candidate.weak_point_count,
            candidate.high_band_count,
        )
        previous_score = (
            previous.school_final_count,
            previous.weak_point_count,
            previous.high_band_count,
        )
        if candidate_score != previous_score:
            return candidate_score > previous_score
        return (candidate.random_rank_key, candidate.source_id_key) < (
            previous.random_rank_key,
            previous.source_id_key,
        )

    ordered_configurations: dict[int, tuple[_V3ConfigurationDescriptor, ...]] = {}
    for chapter_order in chapter_orders:
        dominant: dict[
            tuple[int, frozenset[str], tuple[int, int, int], int, int, int],
            _V3ConfigurationDescriptor,
        ] = {}
        for configuration in _v3_chapter_configurations(
            chapter_order,
            candidates_by_chapter[chapter_order],
        ):
            descriptor = descriptor_for(configuration)
            descriptor_state = (
                descriptor.integrated_count,
                descriptor.cross_chapter_duplicate_groups,
                descriptor.objective_type_counts,
                descriptor.standardized_type_mask,
                descriptor.review_band_mask,
                descriptor.foundation_count,
            )
            previous = dominant.get(descriptor_state)
            if previous is None or descriptor_is_better(descriptor, previous):
                dominant[descriptor_state] = descriptor
        if not dominant:
            raise FinalReviewCompositionError(
                "final_review_composition_constraints_unsatisfied"
            )
        ordered_configurations[chapter_order] = tuple(
            sorted(
                dominant.values(),
                key=lambda descriptor: (
                    -descriptor.school_final_count,
                    -descriptor.weak_point_count,
                    -descriptor.high_band_count,
                    descriptor.random_rank_key,
                    descriptor.source_id_key,
                ),
            )
        )

    suffix_type_masks = [0] * (len(chapter_orders) + 1)
    suffix_band_masks = [0] * (len(chapter_orders) + 1)
    suffix_integrated_capacity = [0] * (len(chapter_orders) + 1)
    for index in range(len(chapter_orders) - 1, -1, -1):
        descriptors = ordered_configurations[chapter_orders[index]]
        suffix_type_masks[index] = suffix_type_masks[index + 1]
        suffix_band_masks[index] = suffix_band_masks[index + 1]
        for descriptor in descriptors:
            suffix_type_masks[index] |= descriptor.standardized_type_mask
            suffix_band_masks[index] |= descriptor.review_band_mask
        suffix_integrated_capacity[index] = suffix_integrated_capacity[index + 1] + int(
            any(descriptor.integrated_count for descriptor in descriptors)
        )

    def path_is_better(
        candidate: _V3CompositionPath,
        previous: _V3CompositionPath,
    ) -> bool:
        if (
            candidate.integrated_chapter_priority
            != previous.integrated_chapter_priority
        ):
            return (
                candidate.integrated_chapter_priority
                < previous.integrated_chapter_priority
            )
        if candidate.score != previous.score:
            return candidate.score > previous.score
        return (candidate.random_rank_key, candidate.source_id_key) < (
            previous.random_rank_key,
            previous.source_id_key,
        )

    initial_state: tuple[
        int, tuple[int, int, int], int, int, int, frozenset[str]
    ] = (0, (0, 0, 0), 0, 0, 0, frozenset())
    paths: dict[
        tuple[int, tuple[int, int, int], int, int, int, frozenset[str]],
        _V3CompositionPath,
    ] = {
        initial_state: _V3CompositionPath(
            score=(0, 0, 0),
            integrated_chapter_priority=(),
            random_rank_key=(),
            source_id_key=(),
            configurations=(),
        )
    }
    for index, chapter_order in enumerate(chapter_orders):
        next_paths: dict[
            tuple[int, tuple[int, int, int], int, int, int, frozenset[str]],
            _V3CompositionPath,
        ] = {}
        remaining_chapter_count = len(chapter_orders) - index - 1
        for (
            integrated_count,
            objective_type_counts,
            standardized_type_mask,
            review_band_mask,
            foundation_count,
            used_duplicate_groups,
        ), path in paths.items():
            for descriptor in ordered_configurations[chapter_order]:
                if descriptor.cross_chapter_duplicate_groups & used_duplicate_groups:
                    continue
                next_integrated_count = integrated_count + descriptor.integrated_count
                if (
                    next_integrated_count > 3
                    or next_integrated_count + remaining_chapter_count < 3
                    or next_integrated_count + suffix_integrated_capacity[index + 1] < 3
                ):
                    continue
                next_objective_type_counts = (
                    objective_type_counts[0] + descriptor.objective_type_counts[0],
                    objective_type_counts[1] + descriptor.objective_type_counts[1],
                    objective_type_counts[2] + descriptor.objective_type_counts[2],
                )
                if max(next_objective_type_counts) > 12:
                    continue
                next_foundation_count = foundation_count + descriptor.foundation_count
                if next_foundation_count > 12:
                    continue
                next_standardized_type_mask = (
                    standardized_type_mask | descriptor.standardized_type_mask
                )
                next_review_band_mask = review_band_mask | descriptor.review_band_mask
                if (
                    next_standardized_type_mask | suffix_type_masks[index + 1]
                ) != expected_standardized_type_mask or (
                    next_review_band_mask | suffix_band_masks[index + 1]
                ) != expected_review_band_mask:
                    continue
                path_state = (
                    next_integrated_count,
                    next_objective_type_counts,
                    next_standardized_type_mask,
                    next_review_band_mask,
                    next_foundation_count,
                    used_duplicate_groups | descriptor.cross_chapter_duplicate_groups,
                )
                candidate_path = _V3CompositionPath(
                    score=(
                        path.score[0] + descriptor.school_final_count,
                        path.score[1] + descriptor.weak_point_count,
                        path.score[2] + descriptor.high_band_count,
                    ),
                    integrated_chapter_priority=tuple(
                        sorted(
                            (
                                *path.integrated_chapter_priority,
                                *(
                                    (integrated_chapter_priorities[chapter_order],)
                                    if descriptor.integrated_count
                                    else ()
                                ),
                            )
                        )
                    ),
                    random_rank_key=path.random_rank_key + descriptor.random_rank_key,
                    source_id_key=path.source_id_key + descriptor.source_id_key,
                    configurations=(*path.configurations, descriptor.configuration),
                )
                previous_path = next_paths.get(path_state)
                if previous_path is None or path_is_better(candidate_path, previous_path):
                    next_paths[path_state] = candidate_path
        paths = next_paths
        if not paths:
            raise FinalReviewCompositionError(
                "final_review_composition_constraints_unsatisfied"
            )

    feasible_paths = [
        path
        for (
            integrated_count,
            _,
            standardized_type_mask,
            review_band_mask,
            foundation_count,
            _,
        ), path in paths.items()
        if integrated_count == 3
        and standardized_type_mask == expected_standardized_type_mask
        and review_band_mask == expected_review_band_mask
        and foundation_count <= 12
    ]
    if not feasible_paths:
        raise FinalReviewCompositionError("final_review_composition_constraints_unsatisfied")
    best_selection = min(
        feasible_paths,
        key=lambda path: (
            path.integrated_chapter_priority,
            -path.score[0],
            -path.score[1],
            -path.score[2],
            path.random_rank_key,
            path.source_id_key,
        ),
    ).configurations
    chosen = [
        candidate for configuration in best_selection for candidate in configuration.candidates
    ]
    type_group_counts = {
        group: sum(_v3_type_group(candidate) == group for candidate in chosen)
        for group in FINAL_REVIEW_V3_TYPE_GROUP_TARGETS
    }
    selected_type_counts = Counter(candidate.standardized_type or "" for candidate in chosen)
    selected_band_counts = Counter(
        candidate.review_difficulty_band or "" for candidate in chosen
    )
    question_source_ids = tuple(candidate.source_id for candidate in chosen)
    estimated_minutes = math.ceil(
        (
            type_group_counts["objective"]
            + (3 * type_group_counts["expression"])
            + (6 * type_group_counts["integrated"])
        )
        / 5
    ) * 5
    composition_digest = final_review_v3_composition_digest(
        content_version_identity=_v3_content_version_identity(
            candidates_by_chapter,
            chapter_orders,
        ),
        question_source_ids=question_source_ids,
        random_seed=random_seed,
        review_band_counts=selected_band_counts,
        standardized_type_counts=selected_type_counts,
        type_group_counts=type_group_counts,
    )
    return FinalReviewComposition(
        question_source_ids=question_source_ids,
        type_group_counts=MappingProxyType(type_group_counts),
        standardized_type_counts=MappingProxyType(dict(sorted(selected_type_counts.items()))),
        review_band_counts=MappingProxyType(dict(sorted(selected_band_counts.items()))),
        estimated_minutes=estimated_minutes,
        composition_digest=composition_digest,
    )
