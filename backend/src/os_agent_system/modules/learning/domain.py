from __future__ import annotations

import math
import random
import re
from dataclasses import dataclass

MASTERY_ALGORITHM_VERSION = "mastery-ewma-v1"
STAGE_EVALUATION_VERSION = "stage-eval-v2"
REVIEW_LADDER_VERSION = "review-ladder-v1"
REVIEW_INTERVAL_LADDER = (1, 3, 7, 14, 30)
MAX_STAGE_WEAK_POINTS = 3
ADAPTIVE_RETEST_POLICY_MARKER = "薄弱点小题量重测"
ADAPTIVE_RETEST_POLICY_MACHINE_MARKER = (
    "weak_points_then_required_review_then_stage_transfer"
)
ADAPTIVE_RETEST_MAX_QUESTION_COUNT = 6
ADAPTIVE_RETEST_MIN_QUESTION_COUNT = 2


class InsufficientQuestionPool(ValueError):
    def __init__(self, requested: int, available: int) -> None:
        super().__init__(
            f"Question pool cannot satisfy no-repeat assembly: requested={requested}, "
            f"available={available}"
        )
        self.requested = requested
        self.available = available


class InsufficientKnowledgeCoverage(ValueError):
    def __init__(self, missing_source_ids: set[str]) -> None:
        self.missing_source_ids = tuple(sorted(missing_source_ids))
        super().__init__(
            "Question pool cannot cover required knowledge points: "
            + ", ".join(self.missing_source_ids)
        )


@dataclass(frozen=True)
class QuestionCandidate:
    source_id: str
    question_type: str
    difficulty: str | None
    knowledge_point_source_ids: tuple[str, ...]
    duplicate_group: str | None = None
    asset_ready: bool = True
    audience: str | None = None
    standardized_type: str | None = None
    review_difficulty_band: str | None = None
    source_type: str | None = None

    @property
    def type_group(self) -> str:
        normalized = self.question_type.strip()
        if "选择" in normalized:
            return "choice"
        if "判断" in normalized or "填空" in normalized:
            return "objective_other"
        if any(marker in normalized for marker in ("简答", "综合", "名词解释")):
            return "subjective"
        return "other"


def adaptive_retest_policy_enabled(policy: str | None) -> bool:
    rendered = policy or ""
    return (
        ADAPTIVE_RETEST_POLICY_MARKER in rendered
        or ADAPTIVE_RETEST_POLICY_MACHINE_MARKER in rendered
    )


def question_candidate_capacity(
    candidates: list[QuestionCandidate],
    excluded_source_ids: set[str] | None = None,
) -> int:
    excluded = excluded_source_ids or set()
    unique: dict[str, QuestionCandidate] = {}
    for candidate in sorted(candidates, key=lambda item: item.source_id):
        if candidate.source_id not in excluded and candidate.asset_ready:
            unique.setdefault(candidate.source_id, candidate)
    return len(
        {
            (
                f"group:{candidate.duplicate_group}"
                if candidate.duplicate_group
                else f"question:{candidate.source_id}"
            )
            for candidate in unique.values()
        }
    )


def remaining_retest_opportunities(
    *,
    retest_opportunities: int,
    attempts_used: int,
    latest_passed: bool | None,
) -> int:
    if retest_opportunities < 0:
        raise ValueError("retest_opportunities must be non-negative")
    if attempts_used < 0:
        raise ValueError("attempts_used must be non-negative")
    if latest_passed is True:
        return 0
    completed_retests = max(0, attempts_used - 1)
    return max(0, retest_opportunities - completed_retests)


def adaptive_retest_question_count(
    *,
    policy: str | None,
    initial_question_count: int,
    retest_opportunities: int,
    pool_capacity: int,
    weak_knowledge_point_count: int,
) -> int:
    if not adaptive_retest_policy_enabled(policy):
        return initial_question_count
    if initial_question_count <= 0:
        raise ValueError("initial_question_count must be positive")
    if retest_opportunities <= 0:
        raise ValueError("retest_opportunities must be positive")
    safe_pool_cap = 1 + (
        (pool_capacity - initial_question_count) // retest_opportunities
    )
    question_count = min(
        initial_question_count,
        ADAPTIVE_RETEST_MAX_QUESTION_COUNT,
        2 * max(1, weak_knowledge_point_count),
        safe_pool_cap,
    )
    if question_count < ADAPTIVE_RETEST_MIN_QUESTION_COUNT:
        raise InsufficientQuestionPool(
            ADAPTIVE_RETEST_MIN_QUESTION_COUNT,
            max(0, safe_pool_cap),
        )
    return question_count


def blueprint_type_targets(text: str | None, question_count: int) -> dict[str, int]:
    if question_count <= 0:
        raise ValueError("question_count must be positive")
    rendered = text or ""
    patterns = {
        "choice": r"选择题\s*(\d+(?:\.\d+)?)\s*%",
        "objective_other": r"判断\s*/\s*填空题\s*(\d+(?:\.\d+)?)\s*%",
        "subjective": r"简答\s*/\s*综合题\s*(\d+(?:\.\d+)?)\s*%",
    }
    percentages: dict[str, float] = {}
    for group, pattern in patterns.items():
        match = re.search(pattern, rendered)
        if match is not None:
            percentages[group] = float(match.group(1))
    total = sum(percentages.values())
    if not percentages or total <= 0:
        return {}
    raw = {
        group: question_count * percentage / total
        for group, percentage in percentages.items()
    }
    targets = {group: math.floor(value) for group, value in raw.items()}
    remainder = question_count - sum(targets.values())
    stable_order = {group: index for index, group in enumerate(patterns)}
    for group in sorted(
        raw,
        key=lambda item: (
            -(raw[item] - targets[item]),
            stable_order[item],
        ),
    )[:remainder]:
        targets[group] += 1
    return targets


def assemble_blueprint_questions(
    candidates: list[QuestionCandidate],
    question_count: int,
    excluded_source_ids: set[str],
    random_seed: int,
    *,
    type_targets: dict[str, int] | None = None,
    preferred_knowledge_point_source_ids: set[str] | None = None,
    preferred_difficulty: str | None = None,
    required_knowledge_point_source_ids: set[str] | None = None,
) -> list[str]:
    if question_count <= 0:
        raise ValueError("question_count must be positive")
    unique: dict[str, QuestionCandidate] = {}
    for candidate in sorted(candidates, key=lambda item: item.source_id):
        if (
            candidate.source_id not in excluded_source_ids
            and candidate.asset_ready
        ):
            unique.setdefault(candidate.source_id, candidate)
    usable = list(unique.values())
    capacity = question_candidate_capacity(usable)
    if capacity < question_count:
        raise InsufficientQuestionPool(question_count, capacity)

    ordered = sorted(usable, key=lambda item: item.source_id)
    random.Random(random_seed).shuffle(ordered)
    random_rank = {
        candidate.source_id: rank for rank, candidate in enumerate(ordered)
    }
    requested_types = type_targets or {}
    preferred_ids = preferred_knowledge_point_source_ids or set()
    required_ids = required_knowledge_point_source_ids or set()
    type_counts: dict[str, int] = {}
    covered_preferred_ids: set[str] = set()
    covered_required_ids: set[str] = set()
    used_duplicate_groups: set[str] = set()
    selected: list[QuestionCandidate] = []

    while len(selected) < question_count:
        available = [
            candidate
            for candidate in usable
            if candidate not in selected
            and (
                candidate.duplicate_group is None
                or candidate.duplicate_group not in used_duplicate_groups
            )
        ]
        if not available:
            raise InsufficientQuestionPool(question_count, len(selected))

        def priority(candidate: QuestionCandidate) -> tuple[int, int, int, int, int, int]:
            type_deficit = max(
                0,
                requested_types.get(candidate.type_group, 0)
                - type_counts.get(candidate.type_group, 0),
            )
            candidate_ids = set(candidate.knowledge_point_source_ids)
            uncovered_required = len(
                candidate_ids & (required_ids - covered_required_ids)
            )
            uncovered_preferred = len(
                candidate_ids & (preferred_ids - covered_preferred_ids)
            )
            any_preferred = int(bool(candidate_ids & preferred_ids))
            difficulty_match = int(
                bool(preferred_difficulty)
                and candidate.difficulty == preferred_difficulty
            )
            return (
                uncovered_required,
                type_deficit,
                uncovered_preferred,
                any_preferred,
                difficulty_match,
                -random_rank[candidate.source_id],
            )

        chosen = max(available, key=priority)
        selected.append(chosen)
        type_counts[chosen.type_group] = type_counts.get(chosen.type_group, 0) + 1
        covered_preferred_ids.update(
            set(chosen.knowledge_point_source_ids) & preferred_ids
        )
        covered_required_ids.update(
            set(chosen.knowledge_point_source_ids) & required_ids
        )
        if chosen.duplicate_group:
            used_duplicate_groups.add(chosen.duplicate_group)
    if missing := required_ids - covered_required_ids:
        raise InsufficientKnowledgeCoverage(missing)
    return [candidate.source_id for candidate in selected]


def assemble_questions(
    question_source_ids: list[str],
    question_count: int,
    excluded_source_ids: set[str],
    random_seed: int,
) -> list[str]:
    if question_count <= 0:
        raise ValueError("question_count must be positive")
    unique_candidates = sorted(set(question_source_ids) - excluded_source_ids)
    if len(unique_candidates) < question_count:
        raise InsufficientQuestionPool(question_count, len(unique_candidates))
    return random.Random(random_seed).sample(unique_candidates, question_count)


def update_mastery(
    previous_mastery: float,
    performance: float,
    confidence: float | None,
) -> float:
    if not 0 <= previous_mastery <= 1:
        raise ValueError("previous_mastery must be between 0 and 1")
    if not 0 <= performance <= 1:
        raise ValueError("performance must be between 0 and 1")
    if confidence is not None and not 0 <= confidence <= 1:
        raise ValueError("confidence must be between 0 and 1")

    effective_confidence = 0.5 if confidence is None else confidence
    learning_rate = 0.15 + (0.20 * effective_confidence)
    updated = previous_mastery + learning_rate * (performance - previous_mastery)
    return round(min(1.0, max(0.0, updated)), 4)


def next_review_interval_days(previous_interval_days: int | None) -> int:
    if previous_interval_days is None:
        return REVIEW_INTERVAL_LADDER[0]
    for step in REVIEW_INTERVAL_LADDER:
        if step > previous_interval_days:
            return step
    return REVIEW_INTERVAL_LADDER[-1]


@dataclass(frozen=True)
class ScoredEvidence:
    score: float
    knowledge_point_source_ids: tuple[str, ...]
    core: bool = False
    weight: float = 1.0


@dataclass(frozen=True)
class WeaknessEvidence:
    knowledge_point_source_id: str
    weighted_average_score: float
    evidence_count: int
    below_weakness_line_count: int


@dataclass(frozen=True)
class StageEvaluation:
    score: float
    core_score: float | None
    passed: bool
    weakness_evidence: tuple[WeaknessEvidence, ...]
    evaluation_version: str = STAGE_EVALUATION_VERSION

    @property
    def weak_knowledge_point_source_ids(self) -> tuple[str, ...]:
        return tuple(
            item.knowledge_point_source_id for item in self.weakness_evidence
        )


def evaluate_stage(
    evidence: list[ScoredEvidence],
    pass_line: float,
    core_floor: float | None,
    weakness_line: float = 0.6,
) -> StageEvaluation:
    if not evidence:
        raise ValueError("at least one evidence item is required")
    for threshold in (pass_line, weakness_line):
        if not 0 <= threshold <= 1:
            raise ValueError("thresholds must be between 0 and 1")
    if core_floor is not None and not 0 <= core_floor <= 1:
        raise ValueError("core_floor must be between 0 and 1")
    if any(not 0 <= item.score <= 1 or item.weight <= 0 for item in evidence):
        raise ValueError("scores must be between 0 and 1 and weights must be positive")

    total_weight = sum(item.weight for item in evidence)
    score = sum(item.score * item.weight for item in evidence) / total_weight
    core_items = [item for item in evidence if item.core]
    core_score = (
        sum(item.score * item.weight for item in core_items)
        / sum(item.weight for item in core_items)
        if core_items
        else None
    )
    core_passed = core_floor is None or (core_score is not None and core_score >= core_floor)
    evidence_by_knowledge_point: dict[str, list[ScoredEvidence]] = {}
    weak_candidates: set[str] = set()
    for item in evidence:
        for knowledge_point_id in set(item.knowledge_point_source_ids):
            evidence_by_knowledge_point.setdefault(knowledge_point_id, []).append(item)
            if item.score < weakness_line:
                weak_candidates.add(knowledge_point_id)

    weakness_evidence = []
    for knowledge_point_id in weak_candidates:
        point_evidence = evidence_by_knowledge_point[knowledge_point_id]
        point_weight = sum(item.weight for item in point_evidence)
        weighted_average_score = sum(
            item.score * item.weight for item in point_evidence
        ) / point_weight
        weakness_evidence.append(
            WeaknessEvidence(
                knowledge_point_source_id=knowledge_point_id,
                weighted_average_score=round(weighted_average_score, 4),
                evidence_count=len(point_evidence),
                below_weakness_line_count=sum(
                    item.score < weakness_line for item in point_evidence
                ),
            )
        )
    weakness_evidence.sort(
        key=lambda item: (
            item.weighted_average_score,
            -item.below_weakness_line_count,
            -item.evidence_count,
            item.knowledge_point_source_id,
        )
    )
    return StageEvaluation(
        score=round(score, 4),
        core_score=round(core_score, 4) if core_score is not None else None,
        passed=score >= pass_line and core_passed,
        weakness_evidence=tuple(weakness_evidence[:MAX_STAGE_WEAK_POINTS]),
    )
