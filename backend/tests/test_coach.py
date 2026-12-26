import json
from itertools import product
from time import perf_counter

import pytest
from pydantic import ValidationError
from test_study_tools_api import ROOT, record_counts, start_assessment
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.modules.qa.coach import Challenge, coach_events, grounding
from os_agent_system.modules.qa.course_agent_context import AgentContext
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentEvidence, AgentPage
from os_agent_system.modules.qa.course_agent_prompt import build_agent_prompt
from os_agent_system.modules.qa.study_tools import solve_study_problem

PROBLEM = dict(kind="replacement", algorithm="FIFO", frame_count=3, references=[1, 2, 3, 1, 4])


def test_stream_scope(setup_agent, client, database):
    _, actor, page, gateway = setup_agent
    client.app.state.model_gateway = gateway
    body = {"page": page.model_dump(), "task": {"problem": PROBLEM, "prediction": 2}}
    before = record_counts(database)
    response = client.post(ROOT + "/tools/coach", json=body)
    assert response.status_code == 200, response.text
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [e["event"] for e in events] == ["trace", "compare", "decision"]
    assert events[1]["split"] == 4 and events[2]["action"] == "contrast"
    assert response.headers["cache-control"] == "no-store"
    assert record_counts(database) == before
    assert (
        client.post(
            ROOT + "/tools/coach",
            json={**body, "page": {**body["page"], "formal_assessment": True}},
        ).status_code
        == 403
    )
    start_assessment(database, actor, page)
    denied = client.post(ROOT + "/tools/coach", json=body)
    assert denied.status_code == 403 and "rows" not in denied.text
    assert gateway.requests == []


def test_grounding_only_uses_authorized_body():
    task = Challenge(problem=PROBLEM, prediction=1)
    req = AgentAsk(
        page=AgentPage(course_id="course"), message="解释这一题", tool_problem=task.problem
    )
    evidence = [
        AgentEvidence(id=str(i), label="例", text=t, source="book", url="/", version="1")
        for i, t in enumerate(["FIFO", "FIFO 命中", "不相关"])
    ]
    context = AgentContext(evidence=evidence, heading_evidence_ids={"0"})

    def render(limited):
        return build_agent_prompt(
            req,
            context,
            summary={},
            shared_answers=[],
            history=[],
            memories=[],
            assessment_limited=limited,
        )

    assert '"candidate_ids": ["1"]' in render(False)
    assert "teaching_context" not in render(True)
    assert "program_calculation" not in render(True)
    assert (
        grounding({"kind": "paging", "outcome": "missing_page_entry", "status": "needs_input"}, [])[
            "next_action"
        ]
        == "clarify"
    )


@pytest.mark.parametrize(
    "prediction,action",
    [(1, "transfer"), (2, "contrast"), ("hit", "rebuild"), ("unsure", "contrast")],
)
def test_routes(prediction, action):
    task = Challenge(problem=PROBLEM, prediction=prediction)
    trace, compare, result = coach_events(task, solve_study_problem(task.problem))
    assert trace["algorithm"] == task.problem.algorithm
    assert result["action"] == action
    assert compare["rows"][-1]["evicted"] == 2
    again = Challenge(problem=result["next"], prediction="unsure", transfer=True)
    assert again.problem.references != task.problem.references
    solution = solve_study_problem(again.problem)
    feedback = list(coach_events(again, solution))[-1]
    again.prediction = feedback["expected"]
    stop = list(coach_events(again, solution))[-1]
    assert stop["action"] == "stop" and stop["next"] is None


def test_bounds():
    for bad in [True, -1, 1000001, "1"]:
        with pytest.raises(ValidationError):
            Challenge(problem=PROBLEM, prediction=bad)


def test_against_independent_small_state_oracle():
    # Independent queue, recency list and farthest-next-use set with all legal final ties.
    n = 0
    start = perf_counter()
    for rule, capacity, seq in product(
        ["FIFO", "LRU", "OPT"], [1, 2, 3], product(range(3), repeat=5)
    ):
        resident = []
        for i, page in enumerate(seq):
            if page in resident:
                allowed = {"hit"}
                if rule == "LRU":
                    resident.remove(page)
                    resident.append(page)
                continue
            if len(resident) < capacity:
                allowed = {"empty"}
            else:
                allowed = {resident[0]}
                if rule == "OPT":
                    ahead = seq[i + 1 :]
                    scores = {v: ahead.index(v) if v in ahead else 100 for v in resident}
                    allowed = {v for v, d in scores.items() if d == max(scores.values())}
                resident.remove(min(allowed))
            resident.append(page)
        # OPT may keep a different valid intermediate set. Compare before the first
        # ambiguous choice, and validate terminal membership on the actual trace.
        task = Challenge(
            problem={
                **PROBLEM,
                "algorithm": rule,
                "frame_count": capacity,
                "references": list(seq),
            },
            prediction=0,
        )
        trace = solve_study_problem(task.problem)
        if rule == "OPT":
            prev = trace["steps"][-2]["values"]["frames"]
            allowed = {"hit"} if seq[-1] in prev else {"empty"} if None in prev else set(prev)
        for prediction in [0, 1, 2, "hit", "empty", "unsure"]:
            task.prediction = prediction
            result = list(coach_events(task, trace))[-1]
            assert result["correct"] == (prediction in allowed)
            n += 1
    print("checked", n, "judgments in", round(perf_counter() - start, 2), "s")
