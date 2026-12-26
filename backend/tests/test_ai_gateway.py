from __future__ import annotations

import json

import httpx2 as httpx
import pytest

from os_agent_system.core.config import Settings
from os_agent_system.modules.ai.gateway import DisabledModelGateway, ModelRequest
from os_agent_system.modules.ai.qwen import (
    ModelGatewayConfigurationError,
    ModelGatewayError,
    QwenModelGateway,
    build_model_gateway,
    route_qwen_request,
)


def _qwen_settings() -> Settings:
    return Settings(
        environment="test",
        database_url="sqlite+pysqlite:///:memory:",
        model_provider="qwen",
        model_api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model_api_key="sk-test-only-secret",
        model_base_model="qwen3.8-flash",
        model_fast_model="qwen3.8-flash",
        model_strong_model="qwen3.8-flash",
    )


@pytest.mark.parametrize(
    ("purpose", "model_name", "enable_thinking"),
    [
        ("course_qa", "qwen3.8-flash", False),
        ("knowledge_explanation", "qwen3.8-flash", False),
        ("wrong_answer_analysis", "qwen3.8-flash", True),
        ("short_answer_grading", "qwen3.8-flash", True),
        ("algorithm_problem_solving", "qwen3.8-flash", True),
        ("tag_extraction", "qwen3.8-flash", False),
        ("knowledge_classification", "qwen3.8-flash", False),
        ("keyword_generation", "qwen3.8-flash", False),
        ("disputed_answer_review", "qwen3.8-flash", True),
        ("complex_integrated_review", "qwen3.8-flash", True),
    ],
)
def test_qwen_routing_is_explicit(
    purpose: str,
    model_name: str,
    enable_thinking: bool,
) -> None:
    assert route_qwen_request(_qwen_settings(), purpose) == (
        type(route_qwen_request(_qwen_settings(), purpose))(model_name, enable_thinking)
    )


def test_unknown_qwen_purpose_is_rejected() -> None:
    with pytest.raises(ModelGatewayConfigurationError, match="Unsupported model purpose"):
        route_qwen_request(_qwen_settings(), "unreviewed_task")


def test_qwen_gateway_sends_explicit_thinking_contract_and_parses_usage() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers["Authorization"]
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": "解释结果",
                            "reasoning_content": "内部推理摘要",
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 8,
                    "total_tokens": 20,
                    "completion_tokens_details": {"reasoning_tokens": 3},
                },
                "id": "chatcmpl-test-001",
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    gateway = QwenModelGateway(_qwen_settings(), client=client)
    response = gateway.generate(
        ModelRequest(
            purpose="wrong_answer_analysis",
            prompt_version="wrong-analysis-v1",
            input_text="分析这道错题",
        )
    )

    assert captured == {
        "authorization": "Bearer sk-test-only-secret",
        "payload": {
            "model": "qwen3.8-flash",
            "messages": [{"role": "user", "content": "分析这道错题"}],
            "enable_thinking": True,
            "max_completion_tokens": 4096,
            "stream": False,
            "thinking_budget": 2048,
        },
    }
    assert response.text == "解释结果"
    assert response.reasoning_text == "内部推理摘要"
    assert response.model_name == "qwen3.8-flash"
    assert response.thinking_enabled is True
    assert response.usage["total_tokens"] == 20
    assert response.usage["completion_tokens_details.reasoning_tokens"] == 3
    assert response.finish_reason == "stop"
    assert response.request_id == "chatcmpl-test-001"


def test_qwen_gateway_sanitizes_provider_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "credential rejected"}, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    gateway = QwenModelGateway(_qwen_settings(), client=client)

    with pytest.raises(ModelGatewayError) as captured:
        gateway.generate(ModelRequest("course_qa", "qa-v1", "问题"))

    assert captured.value.code == "provider_http_error"
    assert captured.value.status_code == 401
    assert "sk-test-only-secret" not in str(captured.value)
    assert "credential rejected" not in str(captured.value)


def test_qwen_gateway_distinguishes_timeout_from_other_network_failures() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("provider timeout body", request=request)

    gateway = QwenModelGateway(
        _qwen_settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(ModelGatewayError) as captured:
        gateway.generate(ModelRequest("course_qa", "qa-v1", "问题"))

    assert captured.value.code == "provider_timeout"
    assert "provider timeout body" not in str(captured.value)


@pytest.mark.parametrize(
    "unsafe_base",
    [
        "http://dashscope.aliyuncs.com/compatible-mode/v1",
        "https://attacker.example/compatible-mode/v1",
        "https://dashscope.aliyuncs.com.evil.example/compatible-mode/v1",
        "https://user:password@dashscope.aliyuncs.com/compatible-mode/v1",
        "https://dashscope.aliyuncs.com:8443/compatible-mode/v1",
        "https://dashscope.aliyuncs.com/compatible-mode/v1?redirect=evil",
        "https://dashscope.aliyuncs.com/other/v1",
    ],
)
def test_qwen_gateway_rejects_unapproved_api_base_before_any_request(
    unsafe_base: str,
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, request=request)

    settings = _qwen_settings()
    settings.model_api_base = unsafe_base
    client = httpx.Client(transport=httpx.MockTransport(handler))

    with pytest.raises(ModelGatewayConfigurationError, match="approved"):
        QwenModelGateway(settings, client=client)

    assert calls == 0


def test_unapproved_base_does_not_read_runtime_credential(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    credential = tmp_path / "qwen_api_key"
    reads = 0

    def tracked_read_text(*args, **kwargs) -> str:
        del args, kwargs
        nonlocal reads
        reads += 1
        return "must-not-be-read"

    monkeypatch.setattr(type(credential), "read_text", tracked_read_text)
    settings = Settings(
        environment="test",
        database_url="sqlite+pysqlite:///:memory:",
        model_provider="qwen",
        model_api_base="https://attacker.example/compatible-mode/v1",
        model_api_key_file=credential,
        model_base_model="qwen3.8-flash",
        model_fast_model="qwen3.8-flash",
        model_strong_model="qwen3.8-flash",
    )

    assert settings.model_ready is False
    with pytest.raises(ModelGatewayConfigurationError, match="approved"):
        QwenModelGateway(settings)
    assert reads == 0


def test_qwen_gateway_rejects_malformed_api_key_before_any_request() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, request=request)

    settings = Settings(
        environment="test",
        database_url="sqlite+pysqlite:///:memory:",
        model_provider="qwen",
        model_api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model_api_key="missing-required-prefix",
        model_base_model="qwen3.8-flash",
        model_fast_model="qwen3.8-flash",
        model_strong_model="qwen3.8-flash",
    )
    client = httpx.Client(transport=httpx.MockTransport(handler))

    assert settings.model_ready is False
    with pytest.raises(ModelGatewayConfigurationError, match="key format"):
        QwenModelGateway(settings, client=client)
    assert calls == 0


@pytest.mark.parametrize("finish_reason", ["length", "tool_calls", None])
def test_qwen_gateway_rejects_nonfinal_responses(
    finish_reason: str | None,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": finish_reason,
                        "message": {"content": "不完整内容"},
                    }
                ]
            },
            request=request,
        )

    gateway = QwenModelGateway(
        _qwen_settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    expected = (
        "provider_invalid_response"
        if finish_reason is None
        else "provider_incomplete_response"
    )

    with pytest.raises(ModelGatewayError) as captured:
        gateway.generate(ModelRequest("course_qa", "qa-v1", "问题"))

    assert captured.value.code == expected


def test_qwen_gateway_rejects_provider_partial_response_header() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"x-dashscope-partialresponse": "true"},
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": "部分内容"},
                    }
                ]
            },
            request=request,
        )

    gateway = QwenModelGateway(
        _qwen_settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(ModelGatewayError) as captured:
        gateway.generate(ModelRequest("course_qa", "qa-v1", "问题"))

    assert captured.value.code == "provider_partial_response"


def test_gateway_factory_keeps_disabled_default_offline() -> None:
    gateway = build_model_gateway(Settings(model_provider="disabled"))
    assert isinstance(gateway, DisabledModelGateway)


def test_qwen_key_can_come_from_a_runtime_credential_file(tmp_path) -> None:
    credential = tmp_path / "qwen_api_key"
    credential.write_text("sk-test-only-secret\n", encoding="utf-8")
    settings = Settings(
        environment="test",
        database_url="sqlite+pysqlite:///:memory:",
        model_provider="qwen",
        model_api_base="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model_api_key_file=credential,
        model_base_model="qwen3.8-flash",
        model_fast_model="qwen3.8-flash",
        model_strong_model="qwen3.8-flash",
    )

    assert settings.model_ready is True
    assert settings.resolved_model_api_key == "sk-test-only-secret"
