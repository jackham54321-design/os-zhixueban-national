from __future__ import annotations

import json
from pathlib import Path

import pytest

from os_agent_system.modules.learning.exam_verification import (
    _affine,
    verify_disk_answer,
    verify_reader_answer,
)

PACKET = Path(__file__).resolve().parents[2] / (
    "outputs/20261002-408-eighteen-year-bank/feedback-semantic-probe-r3/feedback-eval-packet.json"
)


def actual(case_id: str) -> dict:
    case = next(c for c in json.loads(PACKET.read_bytes())["cases"] if c["case_id"] == case_id)
    return json.loads(case["prompt"])["questions"][0]


def test_actual_reader_count_alternative_does_not_have_the_fabricated_deadlock() -> None:
    question = actual("2017-46:reasonable_alternative")
    result = verify_reader_answer(question["prompt"], question["response"]["1"]["response"])
    assert result.status == "verified_scoped"
    assert result.states > 10
    assert not result.trace
    assert "两个读者有同时就绪" in "".join(result.facts)
    assert "不证明任意循环" in "".join(result.assumptions)
    assert result.public()["formal_score"] is None


@pytest.mark.parametrize(
    "aliases", [("r", "g", "v", "semZ"), ("readers", "mutex", "writer", "zguard")]
)
def test_reader_aliases_are_not_tied_to_the_golden_lock_names(aliases: tuple[str, ...]) -> None:
    question = actual("2017-46:reasonable_alternative")
    answer = question["response"]["1"]["response"]
    for old, new in zip(("rc", "rm", "wy", "zlock"), aliases, strict=True):
        answer = answer.replace(old, new)
    assert verify_reader_answer(question["prompt"], answer).status == "verified_scoped"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("V(zlock)，再P(wy)", "P(wy);V(zlock)", "资源死锁"),
        ("P(zlock);w=add(y,z);V(zlock)", "w=add(y,z)", "读取z"),
        (
            "T2进入读y，P(zlock);w=add(y,z);V(zlock)，退出读y",
            "T2P(zlock);w=add(y,z);V(zlock)，进入读y，退出读y",
            "读取y",
        ),
        ("y=add(y,w);V(wy)", "V(wy);y=add(y,w)", "写y"),
        ("P(rm);rc++", "rc++;P(rm)", "计数更新"),
        ("if(rc==0)V(wy)", "if(rc==1)V(wy)", ""),
        ("z=add(z,w);V(zlock)", "V(zlock);z=add(z,w)", "写z"),
        ("P(rm);rc--;", "rc--;P(rm);", "计数更新"),
    ],
)
def test_mutated_reader_programs_have_real_counterexamples(
    old: str, new: str, message: str
) -> None:
    question = actual("2017-46:reasonable_alternative")
    original = question["response"]["1"]["response"]
    assert old in original
    result = verify_reader_answer(question["prompt"], original.replace(old, new))
    assert result.status == "counterexample"
    assert result.trace and message in "".join(result.facts)


@pytest.mark.parametrize("replacement", ["y=add(x,y)", "w=add(z,w)", "eval(x)", "w=custom(y,z)"])
def test_unrecognized_or_changed_access_is_not_certified(replacement: str) -> None:
    question = actual("2017-46:reasonable_alternative")
    answer = question["response"]["1"]["response"].replace("w=add(x,y)", replacement)
    assert verify_reader_answer(question["prompt"], answer).status == "unsupported"


def test_state_limit_does_not_turn_an_incomplete_search_into_success() -> None:
    question = actual("2017-46:reasonable_alternative")
    assert (
        verify_reader_answer(
            question["prompt"], question["response"]["1"]["response"], state_limit=1
        ).status
        == "unsupported"
    )


def test_condition_read_must_remain_inside_the_count_mutex() -> None:
    question = actual("2017-46:reasonable_alternative")
    answer = question["response"]["1"]["response"].replace(
        "rc++;if(rc==1)P(wy);V(rm)", "rc++;V(rm);if(rc==1)P(wy)"
    )
    result = verify_reader_answer(question["prompt"], answer)
    assert result.status == "counterexample"
    assert "条件判断" in "".join(result.facts)


@pytest.mark.parametrize("extra", ["另加P(wy)。", "另执行w=add(y,z)。", "rc++。"])
def test_extra_program_operations_outside_parsed_threads_prevent_certification(extra: str) -> None:
    question = actual("2017-46:reasonable_alternative")
    answer = question["response"]["1"]["response"] + extra
    assert verify_reader_answer(question["prompt"], answer).status == "unsupported"


@pytest.mark.parametrize("declaration", ["M=0", "M>0", "M>=0"])
def test_incomplete_or_conflicting_endpoint_declarations_are_not_certified(
    declaration: str,
) -> None:
    question = actual("2010-45:reasonable_alternative")
    result = verify_disk_answer(
        question["prompt"], f"严格C-SCAN，最大磁道{declaration}，总为2M+10.4ms。"
    )
    assert result.status in {"unsupported", "partial"}


def test_actual_conditional_cscan_alternative_is_not_forced_to_clook() -> None:
    question = actual("2010-45:reasonable_alternative")
    result = verify_disk_answer(question["prompt"], question["response"]["2"]["response"])
    assert result.status == "verified_scoped"
    assert "2M+10.4ms" in "".join(result.facts)
    assert "不评价其余分问" in "".join(result.facts)


@pytest.mark.parametrize("head", [80, 100, 110])
def test_cscan_uses_actual_problem_parameters_not_the_original_expected_value(head: int) -> None:
    question = actual("2010-45:reasonable_alternative")
    prompt = question["prompt"].replace("磁头在100号磁道", f"磁头在{head}号磁道")
    lower = max(v for v in (50, 90, 30, 120) if v < head)
    answer = f"严格C-SCAN，最大磁道M≥120，总为2M+({lower}-{head})+20.4ms。"
    assert verify_disk_answer(prompt, answer).status == "verified_scoped"
    assert verify_disk_answer(prompt, answer.replace("20.4", "24.4")).status == "counterexample"


@pytest.mark.parametrize("formula", ["(M-100)+M+90+20.4", "2*M-10+20.4", "2M+10.4", "2*M+52/5"])
def test_equivalent_affine_expressions_are_accepted(formula: str) -> None:
    question = actual("2010-45:reasonable_alternative")
    answer = f"严格C-SCAN，最大磁道M≥120，总为{formula}ms。"
    assert verify_disk_answer(question["prompt"], answer).status == "verified_scoped"


@pytest.mark.parametrize(
    "formula", ["__import__('os').system('anything')", "M*M", "1/0", "M**999", "other+10"]
)
def test_arithmetic_is_restricted_not_executed(formula: str) -> None:
    with pytest.raises((ValueError, SyntaxError)):
        _affine(formula, "M")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("w=add(y,z)", "w=add(x,y)"),
        ("P(wy);y=add(y,w);V(wy)", "P(zlock);z=add(z,w);V(zlock)"),
        ("rc=0", "rc=1"),
        ("rm=wy=zlock=1", "rm=wy=zlock=10"),
        ("rm=wy=zlock=1", "rm=wy=zlock=12"),
        ("rm=wy=zlock=1", "rm=wy=zlock=1;wy=0"),
        ("rm=wy=zlock=1", "rm=wy=zlock=1;wy=0x2"),
        ("rm=wy=zlock=1", "rm=wy=zlock=1-1"),
        ("rm=wy=zlock=1", "rm=wy=zlock=1+1"),
        ("rm=wy=zlock=1", "rm=wy=zlock=1/2"),
        ("rc=0", "rc=" + "9" * 5000),
        ("rc=0", "obj.rc=0"),
        ("rm=wy=zlock=1", "obj.rm=wy=zlock=1"),
        ("rc=0", "setup(rc=0)"),
        ("zlock", "z"),
    ],
)
def test_independent_review_counterexamples_are_not_certified(old: str, new: str) -> None:
    question = actual("2017-46:reasonable_alternative")
    answer = question["response"]["1"]["response"].replace(old, new)
    assert verify_reader_answer(question["prompt"], answer).status == "unsupported"


def test_source_thread_accesses_are_bound_to_the_verification_model() -> None:
    question = actual("2017-46:reasonable_alternative")
    prompt = question["prompt"].replace("w = add(y,z)", "w = add(x,y)")
    assert (
        verify_reader_answer(prompt, question["response"]["1"]["response"]).status == "unsupported"
    )


def test_disk_endpoint_domain_includes_the_starting_head() -> None:
    question = actual("2010-45:reasonable_alternative")
    prompt = question["prompt"].replace("磁头在100号磁道", "磁头在130号磁道")
    answer = "严格C-SCAN，最大磁道M≥120，总为2M+10.4ms。"
    assert verify_disk_answer(prompt, answer).status == "partial"
    assert verify_disk_answer(prompt, answer.replace("M≥120", "M≥130")).status == "verified_scoped"


def test_affine_literals_do_not_round_an_inexact_answer_into_exact_success() -> None:
    question = actual("2010-45:reasonable_alternative")
    answer = "严格C-SCAN，最大磁道M≥120，总为2M+10.4000000000000001ms。"
    assert verify_disk_answer(question["prompt"], answer).status == "counterexample"
