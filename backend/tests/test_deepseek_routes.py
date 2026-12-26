"""No external traffic. Protect recipient changes and the send-time authority check."""

from dataclasses import replace

import httpx2
import pytest
from pydantic import SecretStr
from test_ai_gateway import _qwen_settings
from test_course_agent_service import ask, key
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.modules.ai.deepseek import ENDPOINT, MODEL, TutorGateway
from os_agent_system.modules.ai.gateway import ModelRequest
from os_agent_system.modules.ai.qwen import (
    ModelGatewayConfigurationError,
    ModelGatewayError,
    build_model_gateway,
)
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa import intent
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentPage, answer_purpose
from os_agent_system.modules.qa.course_agent_notice import NOTICE_SHA256
from os_agent_system.modules.qa.course_agent_service import CourseAgentService


def configured():
    settings = _qwen_settings()
    settings.global_qa_enabled = True
    settings.global_qa_official_reading = "high"
    settings.global_qa_official_complex = "low"
    return settings


def test_unavailable_no_silent_fallback(tmp_path):
    cfg = configured()
    with pytest.raises(ModelGatewayConfigurationError):
        build_model_gateway(cfg)
    path = tmp_path / "trial"
    path.write_text("not-an-actual-test-key")
    path.chmod(0o644)
    cfg.global_qa_official_key_file = path
    with pytest.raises(ModelGatewayConfigurationError):
        build_model_gateway(cfg)
    path.chmod(0o600)
    link = tmp_path / "reference"
    link.symlink_to(path)
    cfg.global_qa_official_key_file = link
    assert cfg.official_tutor_secret() is None
    cfg.global_qa_official_key_file = path
    gw = build_model_gateway(cfg)
    assert isinstance(gw, TutorGateway)
    gw.close()
    with pytest.raises(ModelGatewayConfigurationError):
        TutorGateway(cfg, SecretStr(cfg.resolved_model_api_key))


def test_text_route_only_after_authority(monkeypatch):
    cfg = configured()
    other = SecretStr("not-an-actual-test-key")
    gw = TutorGateway(cfg, other)
    events = []

    def post(self, endpoint, **kwargs):
        if self is gw.direct._client:
            assert endpoint == ENDPOINT
            assert kwargs["headers"]["Authorization"] == "Bearer " + other.get_secret_value()
            assert kwargs["json"]["model"] == MODEL
            assert kwargs["json"]["thinking"] == {"type": "enabled"}
            assert "enable_thinking" not in kwargs["json"]
            assert "tools" not in kwargs["json"]
        else:
            assert self is gw.bailian._client and "dashscope.aliyuncs.com" in endpoint
            assert kwargs["headers"]["Authorization"] == "Bearer " + cfg.resolved_model_api_key
        kwargs["extensions"]["trace"]("http11.send_request_headers.started", {})
        events.append(kwargs["json"].get("reasoning_effort", kwargs["json"]["model"]))
        return httpx2.Response(
            200,
            request=httpx2.Request("POST", endpoint),
            json={
                "model": MODEL,
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": "{}", "reasoning_content": "internal"},
                    }
                ],
            },
        )

    monkeypatch.setattr(httpx2.Client, "post", post)
    request = ModelRequest(
        "global_course_qa_complex",
        "test",
        "synthetic",
        before_dispatch=lambda: events.append("gate"),
        on_dispatch=lambda: events.append("release"),
    )
    try:
        out = gw.generate(replace(request, reading=True))
        assert out.provider == "deepseek" and out.reasoning_text is None
        gw.generate(request)
        for purpose in ("global_course_qa", "global_course_memory"):
            gw.generate(replace(request, purpose=purpose))
        gw.generate(replace(request, purpose="global_course_qa", image="data:image/png;base64,AA"))
        assert events == [
            item
            for effort in ["high", "low"] + ["qwen3.8-flash"] * 3
            for item in ["gate", effort, "release"]
        ]
        with pytest.raises(ModelGatewayError):
            gw.generate(replace(request, before_dispatch=None))
        with pytest.raises(ModelGatewayError):
            gw.direct.complete(replace(request, before_dispatch=None),"low")
        with pytest.raises(ModelGatewayError):
            gw.generate(replace(request, image="data:image/png;base64,AA"))
        with pytest.raises(ModelGatewayError):
            gw.direct._send(request, None, "https://invalid.example", {"model": MODEL}, "deepseek")

        def deny():
            raise CourseAgentError("revoked", 403)

        with pytest.raises(CourseAgentError):
            gw.generate(replace(request, before_dispatch=deny))
        assert len(events) == 16 and events[-1] == "release"
    finally:
        gw.close()


def test_previous_consent_cannot_cover_new_recipient(setup_agent):
    old, actor, page, fake = setup_agent
    cfg = old.settings.model_copy(
        update={"global_qa_official_reading": "high", "global_qa_official_complex": "high"}
    )
    service = CourseAgentService(old.sessions, fake, cfg)
    policy = service.policy(actor, page)
    assert not policy["consented"] and "DeepSeek 官方" in policy["notice"]
    assert "DeepSeek 官方" in policy["recipient_summary"]
    with pytest.raises(CourseAgentError):
        service.consent(actor, page, NOTICE_SHA256, True)
    with pytest.raises(CourseAgentError):
        service.answer(actor, ask(page), key())
    assert not fake.requests
    service.consent(actor, page, policy["notice_sha256"], True)
    assert service.policy(actor, page)["consented"]
    assert not old.policy(actor, page)["consented"]


@pytest.mark.parametrize(
    "message",
    ["三个页框用FIFO缺页几次?", "磁头在48，下一站到哪?", "逻辑地址515，物理地址是多少?"],
)
def test_numeric_informal_routing(message):
    assert (
        answer_purpose(AgentAsk(page=AgentPage(course_id="c"), message=message))
        == "global_course_qa_complex"
    )


@pytest.mark.parametrize(("message", "expected"), [
    ("磁头在50，20和70在等，按电梯法先访问谁？", True),
    ("磁头在50，20和70在等，按SCAN向上先访问谁？", False),
    ("磁头在50，20和70在等，按最短寻道时间优先下一站到哪里？", False),
    ("逻辑地址2055，页长1024字节，物理地址是多少？", True),
    ("页号3，页内偏移8，页框号7，每页1KB，求物理地址。", False),
    ("题干里的两个页框数对不上，帮我看一下", True),
    ("它现在到底是在等什么？", True),
    ("我想问的是「进程状态」。它现在到底是在等什么？", False),
    ("计算机操作系统的主要功能是什么？", False),
])
def test_route_ambiguity(message, expected):
    req = AgentAsk(page=AgentPage(course_id="c"), message=message)
    assert intent.needs_clarification(req) == expected
    for update in ({"explanation": "full"}, {"conversation_id": "previous"},
                   {"use_my_answer": True}, {"prepare_problem": True}):
        assert not intent.needs_clarification(req.model_copy(update=update))
    if message.startswith("计算机"):
        assert answer_purpose(req) == "global_course_qa"


def test_off_is_direct_without_thinking_and_no_retry(monkeypatch):
    cfg = configured().model_copy(update={
        "global_qa_official_reading": "off", "global_qa_official_complex": "high"
    })
    gateway = TutorGateway(cfg, SecretStr("not-an-actual-test-key"))
    calls = []
    def post(self, url, **kwargs):
        assert self is gateway.direct._client and url == ENDPOINT
        kwargs["extensions"]["trace"]("http11.send_request_headers.started", {})
        body = kwargs["json"]
        calls.append((body["thinking"]["type"], body.get("reasoning_effort")))
        return httpx2.Response(429, request=httpx2.Request("POST", url))
    monkeypatch.setattr(httpx2.Client, "post", post)
    try:
        for reading in (True, False):
            req = ModelRequest("global_course_qa_complex", "test", "synthetic", reading=reading,
                               before_dispatch=lambda: None, on_dispatch=lambda: None)
            with pytest.raises(ModelGatewayError, match="provider_http_error"):
                gateway.generate(req)
        assert calls == [("disabled", None), ("enabled", "high")]
    finally:
        gateway.close()


def test_automatic_reading_requires_consent_and_separates_memory(setup_agent, monkeypatch):
    from test_course_agent_graph_integration import FirstSourceRetriever
    from test_course_agent_service import response
    from os_agent_system.modules.qa.lesson_checks import catalog

    old, actor, page, gateway = setup_agent
    cfg = old.settings.model_copy(update={
        "global_qa_official_reading": "off", "global_qa_official_complex": "high",
        "global_qa_auto_clarify": True,
    })
    svc = CourseAgentService(old.sessions, gateway, cfg, FirstSourceRetriever())
    monkeypatch.setitem(catalog()["anchors"], page.point_source_id, "04-038")
    prompt = ask(page, "磁头在50，20和77在等，用电梯算法下一站到哪？")
    with pytest.raises(CourseAgentError):
        svc.answer(actor, prompt, key())
    assert not gateway.requests
    consent = svc.policy(actor, page)
    assert "自动识别" in consent["recipient_summary"]
    svc.consent(actor, page, consent["notice_sha256"], True)
    gateway.responses = [replace(response(), text='{"topics":[],"need":"missing","ask":""}')]
    request_id = key()
    clarification = svc.answer(actor, prompt, request_id)
    assert "方向" in clarification["paragraphs"][0]["text"]
    assert svc.answer(actor, prompt, request_id) == clarification
    assert len(gateway.requests) == 1 and gateway.requests[0].reading
    assert "course_evidence" not in gateway.requests[0].input_text
    gateway.responses = [response()]
    svc.answer(actor, ask(page, "往大走", conversation_id=clarification["conversation_id"]), key())
    assert gateway.requests[1].purpose == "global_course_qa_complex"
    assert not gateway.requests[1].reading
    assert len(gateway.requests) == 2


def test_pure_numeric_prompt_does_not_hide_personal_preferences():
    message = "页号2对应页框5，页大小1024，物理地址是多少？"
    assert intent.numeric_task_only(message)
    assert not intent.numeric_task_only("以后先画图再讲。" + message)
    assert not intent.numeric_task_only(message + "我总是算错。")
    assert intent.parameter_reply("往磁道号增大的方向走。")
    assert not intent.parameter_reply("我喜欢往大的方向画。")
