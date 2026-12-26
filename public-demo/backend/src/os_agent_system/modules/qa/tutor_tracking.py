"""On-device prequential estimates from a single learner's first attempts only."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.learning.models import LearningEvent

from .course_agent_authority import AgentAuthority


@dataclass(frozen=True)
class Observation:
    point: str
    task: str
    correct: bool | None
    helped: bool


@dataclass(frozen=True)
class Forecast:
    n: int
    hits: int
    probability: float
    validations: int
    brier: float
    baseline: float

    @property
    def actionable(self) -> bool:
        # A gate for a softer teaching suggestion, never certification or grading.
        return self.n >= 3 and self.validations >= 20 and self.brier < self.baseline


def estimate(rows: list[Observation], point: str) -> Forecast:
    """Beta-binomial shrinkage towards the student's previous course success rate.

    Evaluate one step ahead against that same course-rate baseline before updating.
    Repeated attempts, including retries after assistance, must not inflate either.
    """
    seen = set()
    stats: dict[str, tuple[int, int]] = {}
    total = success = count = 0
    loss = base_loss = 0.0
    for row in rows:
        key = (row.point, row.task)
        if key in seen or not row.task:
            continue
        seen.add(key)
        if row.correct is None or row.helped:
            continue
        n, h = stats.get(row.point, (0, 0))
        prior = (success + 1) / (total + 2)
        if n >= 3:
            pred = (h + 2 * prior) / (n + 2)
            loss += (pred - row.correct) ** 2
            base_loss += (prior - row.correct) ** 2
            count += 1
        stats[row.point] = (n + 1, h + int(row.correct))
        total += 1
        success += int(row.correct)
    n, h = stats.get(point, (0, 0))
    return Forecast(
        n,
        h,
        (h + 2 * (success + 1) / (total + 2)) / (n + 2),
        count,
        loss / max(1, count),
        base_loss / max(1, count),
    )


def forecast(
    session: Session,
    user_id: str,
    authority: AgentAuthority,
    path: str,
    point: str,
    stages: dict[str, str],
) -> Forecast:
    # Most lessons have only one scored item. Pool only inside the approved
    # learning stage and never present this estimate as point mastery.
    data = LearningEvent.payload
    result = data["result"]
    observations = []
    rows = session.execute(
        select(
            data["knowledge_point_source_id"].as_string(),
            data["block_source_id"].as_string(),
            data["numeric_question_fingerprint"].as_string(),
            result["correct"].as_boolean(),
            result["hints_used"].as_integer(),
            result["explanation_viewed"].as_boolean(),
            result["practice_role"].as_string(),
            result["independent"].as_boolean(),
        )
        .where(
            LearningEvent.user_id == user_id,
            LearningEvent.event_type == "checkpoint_attempted",
            data["course_id"].as_string() == authority.course.id,
            data["content_version_id"].as_string() == authority.version.id,
            data["course_path_binding_id"].as_string() == authority.binding_id,
            data["path_type"].as_string() == path,
        )
        .order_by(LearningEvent.occurred_at, LearningEvent.id)
    )
    for key, block, fingerprint, correct, hints, viewed, role, independent in rows:
        if key in stages and block and role in ("concept", "transfer", "delayed_review"):
            observations.append(
                Observation(
                    stages[key],
                    fingerprint or block,
                    correct,
                    hints != 0
                    or viewed is not False
                    or (correct is True and independent is not True),
                )
            )
    return estimate(observations, stages[point])
