# ruff: noqa: RUF001 -- Fullwidth punctuation is intentional regression input.
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from os_agent_system.modules.content.models import Question, QuestionGovernance
from os_agent_system.modules.learning.api import _score_server_side
from os_agent_system.modules.learning.models import QuestionAttempt


def score(expected, response, prompt="填写____和____", kind="填空题"):
    return _score_server_side(
        Question(source_id="fill-regression", question_type=kind,
                 prompt=prompt, standard_answer=expected),
        QuestionGovernance(auto_score_eligibility="eligible"), response,
    )


@pytest.mark.parametrize("response", [
    "系统进程；用户进程", "系统进程,用户进程", "系统进程，用户进程",
    "系统进程;用户进程", "系统进程\n用户进程", " 系统进程 \r\n 用户进程 ",
])
def test_ordered_slots_accept_only_separator_variants(response):
    assert score("系统进程、用户进程", response) == (True, 1.0)


@pytest.mark.parametrize("response", [
    "用户进程；系统进程", "系统进程", "系统进程；用户进程；额外",
    "系统；用户", "不是系统进程；用户进程", "系统进程;;用户进程",
])
def test_ordered_slots_reject_wrong_order_arity_and_substrings(response):
    assert score("系统进程、用户进程", response) == (False, 0.0)


@pytest.mark.parametrize("response", [
    "通道状态字；中断", "CSW、I/O中断", "csw;中断",
    "通道状态字（或CSW）、中断（或I/O中断）",
])
def test_explicit_aliases_are_per_slot_and_do_not_split_io(response):
    assert score("通道状态字（或CSW）、中断（或I/O中断）", response) == (True, 1.0)


@pytest.mark.parametrize("response,correct", [
    ("终端作业", True), ("前台作业", True), ("终端作业(或前台作业)", True),
    ("后台作业", False), ("作业", False), ("前台作业或后台作业", False),
])
def test_one_blank_explicit_alternative(response, correct):
    assert score("终端作业(或前台作业)", response, "优先调度____") == (
        correct, 1.0 if correct else 0.0,
    )


@pytest.mark.parametrize("alias", ["必须或者可以", "或者门"])
def test_alias_interior_or_character_is_not_a_separator(alias):
    expected = f"甲(或{alias})"
    for response in ("甲", alias, expected):
        assert score(expected, response, "填写____") == (True, 1.0)
    for response in ("必须", "者可以", "者门"):
        assert score(expected, response, "填写____") == (False, 0.0)


def test_no_undeclared_synonym_inference():
    expected = "中断装置、操作系统的中断服务程序"
    assert score(expected, "中断装置；操作系统的中断服务程序") == (True, 1.0)
    assert score(expected, "中断装置；中断处理程序") == (False, 0.0)
    assert score("管态（系统态）、目态（用户态）", "系统态、用户态") == (False, 0.0)


@pytest.mark.parametrize("expected,prompt", [
    ("A、B", "____"), ("A、B", "无可识别空位"),
    ("A(或B、C", "____和____"), ("A、、B", "____和____"),
])
def test_malformed_reference_fails_closed(expected, prompt):
    with pytest.raises(HTTPException) as exc:
        score(expected, expected, prompt)
    assert exc.value.detail["code"] == "question_requires_server_grading"


def test_non_fill_and_parenthesized_math_unchanged():
    assert score("A、B", "A;B", kind="选择题") == (False, 0.0)
    assert score("(1,2)", "（1，2）", "坐标____") == (True, 1.0)
    assert score("I/O", "I;O", "接口____") == (False, 0.0)


def test_endpoint_versions_new_fill_scores_and_replays_history(client, database, seeded_ids):
    with database.session_factory.begin() as session:
        for question in session.scalars(select(Question).where(
            Question.content_version_id == seeded_ids["content_version_id"]
        )):
            question.question_type = "填空题"
            question.prompt = "进程分为____和____。"
            question.standard_answer = "系统进程、用户进程"
    started = client.post("/api/v1/learning/sessions", json={
        **seeded_ids, "stage_source_id": "STG-01-1",
    })
    assert started.status_code == 201
    sid = started.json()["id"]
    assembled = client.post("/api/v1/stages/assemble", json={
        "session_id": sid, "stage_source_id": "STG-01-1",
    })
    assert assembled.status_code == 200
    payload = {
        "client_event_id": "fill-separator-regression",
        "stage_attempt_id": assembled.json()["stage_attempt_id"],
        "question_source_id": assembled.json()["question_source_ids"][0],
        "response": "系统进程；用户进程", "confidence": 0.9,
    }
    path = f"/api/v1/learning/sessions/{sid}/attempts"
    submitted = client.post(path, json=payload)
    assert submitted.status_code == 201
    result = submitted.json()
    assert result["score"] == 1 and result["correct"] is True
    assert result["scoring_version"] == "structured-fill-exact-v1"
    assert client.post(path, json=payload).json() == result
    # A stored v1 result remains historical evidence, not a silent regrade.
    with database.session_factory.begin() as session:
        attempt = session.get(QuestionAttempt, result["id"])
        attempt.score = 0.0
        attempt.correct = False
        attempt.scoring_version = "normalized-exact-v1"
        legacy = {**attempt.result_snapshot, "score": 0.0, "correct": False,
                  "scoring_version": "normalized-exact-v1"}
        attempt.result_snapshot = legacy
    assert client.post(path, json=payload).json() == legacy
