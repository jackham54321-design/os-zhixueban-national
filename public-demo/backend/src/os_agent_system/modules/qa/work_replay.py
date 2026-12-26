"""Explain verified differences without treating a compatible trace as a diagnosis."""

from typing import Any

from .study_tools import ReplacementProblem, solve_study_problem


def replacement_replay(
    problem: ReplacementProblem, steps: list[dict[str, Any]], work: list[int], index: int
) -> dict[str, Any] | None:
    """Find the last common frame state before the observed count diverges."""
    if problem.algorithm not in {"FIFO", "LRU"}:
        return None
    other = "FIFO" if problem.algorithm == "LRU" else "LRU"
    alternative = solve_study_problem(problem.model_copy(update={"algorithm": other}))
    rows = [step["values"] for step in alternative["steps"]]
    if any(rows[i]["faults"] != work[i] for i in range(index + 1)):
        return None
    # After re-convergence, earlier differences cannot explain current residency.
    start = index
    while start and rows[start - 1]["frames"] != steps[start - 1]["values"]["frames"]:
        start -= 1
    if start == index:
        return None
    current = steps[start]["values"]
    if current["evicted"] is None or rows[start]["evicted"] is None:
        return None
    return {
        "algorithm": other,
        "start": start + 1,
        "rows": rows,
        "prefix_only": any(row["faults"] != value for row, value in zip(rows, work, strict=True)),
    }
