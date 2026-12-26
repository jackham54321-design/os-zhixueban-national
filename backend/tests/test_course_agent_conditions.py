# Chinese punctuation is intentional in synthetic student questions.
# ruff: noqa: RUF001
from __future__ import annotations

import json

import pytest
from test_course_agent_service import ask, key, response
from test_study_tools_api import PAGING, ROOT, start_assessment
from test_study_tools_api import setup_agent as _study_setup

from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentPage
from os_agent_system.modules.qa.course_agent_prompt import answer_conditions_enabled

setup_agent = _study_setup


def model_answer(gateway, problem=PAGING, *, unsupported_source=False):
    original = response()
    data = json.loads(original.text)
    data["problem_suggestion"] = problem
    if unsupported_source:
        data["paragraphs"][0]["evidence_ids"] = ["E999"]
    gateway.responses[:] = [type(original)(**{
        **original.__dict__, "text":json.dumps(data,ensure_ascii=False),
    })]


@pytest.mark.parametrize("message,mode,limited,enabled", [
    ("2KB页、逻辑地址7169B，页3在框7", "full", False, True),
    ("Available=(1,2)，Allocation等矩阵如何计算", "full", False, True),
    ("按FIFO计算3个页框的缺页", "full", False, True),
    ("2KB页、逻辑地址7169B，页3在框7", "hint", False, False),
    ("2KB页、逻辑地址7169B，页3在框7", "full", True, False),
    ("请解释分页的作用", "full", False, False),
    ("解释操作系统的3个作用", "full", False, False),
])
def test_conditions_only_extend_explicit_full_supported_numerical_questions(
    message, mode, limited, enabled,
):
    request = AgentAsk(page=AgentPage(course_id="synthetic"),message=message,explanation=mode)
    assert answer_conditions_enabled(request,assessment_limited=limited) is enabled
    assert not answer_conditions_enabled(request.model_copy(update={"prepare_problem":True}),
                                         assessment_limited=False)
    assert not answer_conditions_enabled(request.model_copy(update={"page":AgentPage(
        course_id="synthetic",formal_assessment=True)}),assessment_limited=False)


def test_same_full_answer_returns_editable_conditions_without_another_answer_call(
    setup_agent,client,
):
    _service,_actor,page,gateway=setup_agent
    model_answer(gateway)
    client.app.state.model_gateway=gateway
    payload=ask(page,message="2KB页面，逻辑地址7169B，页3在框7，求物理地址。",explanation="full")
    request_key=key()
    result=client.post(ROOT+"/ask",json=payload.model_dump(),headers={"Idempotency-Key":request_key})
    assert result.status_code==200,result.text
    assert result.json()["problem_suggestion"]["address"]==7169
    replay=client.post(ROOT+"/ask",json=payload.model_dump(),headers={"Idempotency-Key":request_key})
    assert replay.status_code==200,replay.text
    assert replay.json()["problem_suggestion"]==result.json()["problem_suggestion"]
    answers=[r for r in gateway.requests if r.purpose!="global_course_memory"]
    assert len(answers)==1
    assert "answer_with_optional_editable_conditions" in answers[0].input_text
    assert "prepare_editable_problem_not_solve" not in answers[0].input_text


@pytest.mark.parametrize("unsupported_source", [False,True])
def test_invalid_optional_conditions_do_not_repair_an_invalid_main_answer(
    setup_agent,client,unsupported_source,
):
    _service,_actor,page,gateway=setup_agent
    model_answer(gateway,{"kind":"paging"},unsupported_source=unsupported_source)
    client.app.state.model_gateway=gateway
    payload=ask(page,message="2KB页、逻辑地址7169B，请完整解释。",explanation="full")
    result=client.post(ROOT+"/ask",json=payload.model_dump(),headers={"Idempotency-Key":key()})
    if unsupported_source:
        assert result.status_code>=400
    else:
        assert result.status_code==200,result.text
        assert "problem_suggestion" not in result.json()
        assert result.json()["paragraphs"]


def test_assessment_hint_cannot_expose_an_unsolicited_conditions_card(setup_agent,client,database):
    _service,actor,page,gateway=setup_agent
    model_answer(gateway)
    client.app.state.model_gateway=gateway
    start_assessment(database,actor,page)
    result=client.post(ROOT+"/ask",json=ask(page,message="2KB分页换算如何理解？",
        explanation="hint").model_dump(),headers={"Idempotency-Key":key()})
    assert result.status_code==200,result.text
    assert "problem_suggestion" not in result.json()
    answer=next(r for r in gateway.requests if r.purpose!="global_course_memory")
    assert "problem_schema" not in answer.input_text


def test_assessment_started_during_full_answer_still_blocks_the_conditions_reply(
    setup_agent,client,database,
):
    _service,actor,page,gateway=setup_agent
    model_answer(gateway)
    original=gateway.generate
    def begin_during_generation(request):
        result=original(request)
        if request.purpose!="global_course_memory":
            start_assessment(database,actor,page)
        return result
    gateway.generate=begin_during_generation
    client.app.state.model_gateway=gateway
    result=client.post(ROOT+"/ask",json=ask(page,message="2KB分页，逻辑地址7169B，请计算。",
        explanation="full").model_dump(),headers={"Idempotency-Key":key()})
    assert result.status_code==403,result.text
    assert "problem_suggestion" not in result.json()
