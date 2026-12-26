from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import httpx2 as httpx
import pytest
from test_ai_gateway import _qwen_settings

from os_agent_system.modules.ai.gateway import ModelRequest
from os_agent_system.modules.ai.qwen import (
    ModelGatewayConfigurationError,
    ModelGatewayError,
    QwenModelGateway,
    route_qwen_request,
)


@pytest.mark.parametrize(
    "purpose",
    [
        "global_course_qa",
        "global_course_qa_complex",
        "global_course_memory",
    ],
)
def test_global_routes_are_disabled_by_default(purpose: str) -> None:
    with pytest.raises(ModelGatewayConfigurationError, match="disabled"):
        route_qwen_request(_qwen_settings(), purpose)


def test_global_models_are_independent_of_the_existing_role_configuration() -> None:
    settings = _qwen_settings()
    settings.global_qa_enabled = True
    settings.model_base_model = "legacy-base"
    settings.model_fast_model = "legacy-fast"
    settings.model_strong_model = "legacy-strong"
    assert route_qwen_request(settings, "course_qa").model_name == "legacy-base"
    assert route_qwen_request(settings, "disputed_answer_review").model_name == "legacy-strong"
    assert route_qwen_request(settings, "global_course_qa").model_name == "qwen3.8-flash"
    assert route_qwen_request(settings, "global_course_memory").model_name == "qwen3.8-flash"
    assert route_qwen_request(settings, "global_course_qa_complex").model_name == (
        "deepseek-v4.1-flash-1017"
    )


def test_unapproved_global_model_is_rejected_without_a_provider_request() -> None:
    settings = _qwen_settings()
    settings.global_qa_enabled = True
    settings.global_qa_strong_model = "qwen3.8-max"
    with pytest.raises(ModelGatewayConfigurationError, match="not approved"):
        route_qwen_request(settings, "global_course_qa_complex")


@pytest.mark.parametrize(
    "purpose,model,limit",
    [
        ("global_course_qa", "qwen3.8-flash", 8192),
        ("global_course_memory", "qwen3.8-flash", 2048),
        ("global_course_qa_complex", "deepseek-v4.1-flash-1017", 8192),
    ],
)
def test_global_payload_has_model_specific_limits_and_no_network_tools(
    purpose: str,
    model: str,
    limit: int,
) -> None:
    payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"answer":"example"}'},
                    }
                ]
            },
        )

    settings = _qwen_settings()
    settings.global_qa_enabled = True
    gateway = QwenModelGateway(
        settings, client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    result = gateway.generate(ModelRequest(purpose, "global-qa-v1", "Return JSON."))
    assert result.model_name == model
    payload = payloads[0]
    assert payload["model"] == model
    assert payload["response_format"] == {"type": "json_object"}
    assert "tools" not in payload
    assert "enable_search" not in payload
    assert "thinking_budget" not in payload
    if model.startswith("deepseek"):
        assert payload["max_tokens"] == limit
        assert payload["reasoning_effort"] == "high"
        assert "max_completion_tokens" not in payload
    else:
        assert payload["max_completion_tokens"] == limit
        assert payload["enable_thinking"] is False


@pytest.mark.parametrize(
    "provider_code,expected",
    [
        ("Model.AccessDenied", "Model.AccessDenied"),
        ("AllocationQuota.FreeTierOnly", "AllocationQuota.FreeTierOnly"),
        ("sk-xxxxxxxxxxxxxxxxxxxxxxxx", None),
    ],
)
def test_http_failure_keeps_only_allowlisted_provider_category(provider_code, expected):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "error": {
                    "code": provider_code,
                    "message": "secret-message-sentinel; do not expose raw provider text",
                }
            },
        )

    gateway = QwenModelGateway(
        _qwen_settings(), client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(ModelGatewayError) as caught:
        gateway.generate(ModelRequest("course_qa", "test", "Synthetic test"))
    assert caught.value.provider_error_code == expected
    assert caught.value.status_code == 403
    assert "sentinel" not in str(caught.value) and "sentinel" not in repr(caught.value.__dict__)


def test_real_http11_signals_body_dispatch_before_response():
    """Use a fake loopback server; no student data or external provider is involved."""
    received, allow_response, dispatched = Event(), Event(), Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            received.set()
            assert allow_response.wait(5)
            body = json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings = _qwen_settings()
    settings.global_qa_enabled = True
    gateway = QwenModelGateway(settings)
    gateway._api_base = f"http://127.0.0.1:{server.server_port}"
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                gateway.generate,
                ModelRequest("global_course_qa", "test", "synthetic", on_dispatch=dispatched.set),
            )
            try:
                assert received.wait(5)
                assert dispatched.wait(5)
                assert not future.done()
            finally:
                allow_response.set()
            assert future.result(timeout=5).text == "{}"
    finally:
        allow_response.set()
        gateway.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_guard_runs_before_real_http11_headers_and_releases_after_body():
    received, release_response, allowed, dispatched = Event(), Event(), Event(), Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            assert allowed.is_set()
            self.rfile.read(int(self.headers["Content-Length"]))
            received.set()
            assert release_response.wait(5)
            body = b'{"choices":[{"finish_reason":"stop","message":{"content":"{}"}}]}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings = _qwen_settings()
    settings.global_qa_enabled = True
    gateway = QwenModelGateway(settings)
    gateway._api_base = f"http://127.0.0.1:{server.server_port}"
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                gateway.generate,
                ModelRequest("global_course_qa", "test", "synthetic",
                             before_dispatch=allowed.set, on_dispatch=dispatched.set),
            )
            try:
                assert received.wait(5) and allowed.is_set() and dispatched.wait(5)
                assert not future.done()
            finally:
                release_response.set()
            assert future.result(timeout=5).text == "{}"
    finally:
        release_response.set()
        gateway.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_guard_denial_prevents_real_http11_request_and_injected_transport():
    received, released = Event(), Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.set()

        def log_message(self, *_args):
            pass

    def deny():
        raise RuntimeError("denied before send")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings = _qwen_settings()
    settings.global_qa_enabled = True
    gateway = QwenModelGateway(settings)
    gateway._api_base = f"http://127.0.0.1:{server.server_port}"
    try:
        with pytest.raises(RuntimeError, match="denied before send"):
            gateway.generate(ModelRequest("global_course_qa", "test", "synthetic",
                                          before_dispatch=deny, on_dispatch=released.set))
        assert released.is_set() and not received.is_set()
    finally:
        gateway.close()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    client = httpx.Client(transport=httpx.MockTransport(lambda _request: received.set()))
    try:
        injected = QwenModelGateway(settings, client=client)
        with pytest.raises(ModelGatewayError, match="provider_dispatch_guard_unavailable"):
            injected.generate(ModelRequest("global_course_qa", "test", "synthetic",
                                           before_dispatch=deny, on_dispatch=released.set))
        assert not received.is_set()
    finally:
        client.close()


@pytest.mark.parametrize(
    "event", ["http11.send_request_headers.failed", "http11.send_request_body.failed"]
)
def test_failed_send_trace_also_releases_before_response(event):
    sent, allow_response, dispatched = Event(), Event(), Event()

    def handler(request):
        request.extensions["trace"](event, {})
        sent.set()
        assert allow_response.wait(5)
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}
        )

    settings = _qwen_settings()
    settings.global_qa_enabled = True
    client = httpx.Client(transport=httpx.MockTransport(handler))
    gateway = QwenModelGateway(settings, client=client)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                gateway.generate,
                ModelRequest("global_course_qa", "test", "synthetic", on_dispatch=dispatched.set),
            )
            try:
                assert sent.wait(5) and dispatched.is_set()
                assert not future.done()
            finally:
                allow_response.set()
            assert future.result(timeout=5).text == "{}"
    finally:
        client.close()
