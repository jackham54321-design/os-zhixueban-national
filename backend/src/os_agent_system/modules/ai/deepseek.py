"""DeepSeek's official Chat Completions endpoint, independent of the Bailian credential."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import SecretStr

from os_agent_system.core.config import Settings

from .gateway import ModelRequest, ModelResponse
from .qwen import (
    ModelGatewayConfigurationError,
    ModelGatewayError,
    QwenModelGateway,
    QwenRoute,
    _ChatTransport,
)

ENDPOINT = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"
Effort = Literal["off", "low", "high"]


class DeepSeekFlash(_ChatTransport):
    def __init__(self, settings: Settings, secret: SecretStr) -> None:
        key = secret.get_secret_value()
        if not key.isascii() or not key.isprintable() or " " in key or len(key) < 16:
            raise ModelGatewayConfigurationError("Invalid direct API configuration.")
        super().__init__(settings, key, None)

    def _send(
        self,
        request: ModelRequest,
        route: QwenRoute,
        endpoint: str,
        request_payload: dict[str, Any],
        provider: str,
    ) -> ModelResponse:
        if not request.before_dispatch or not request.on_dispatch:
            raise ModelGatewayError("provider_dispatch_guard_unavailable")
        if endpoint != ENDPOINT or provider != "deepseek" or request_payload.get("model") != MODEL:
            raise ModelGatewayError("direct_route_unavailable")
        return super()._send(request, route, endpoint, request_payload, provider)

    def complete(self, request: ModelRequest, effort: Effort) -> ModelResponse:
        if (
            not self._settings.global_qa_enabled
            or request.purpose not in {"global_course_qa", "global_course_qa_complex"}
            or effort not in ("off", "low", "high")
            or request.image is not None
        ):
            raise ModelGatewayError("direct_route_unavailable")
        thinking = effort != "off"
        body: dict[str, Any] = {
            "model": MODEL,
            "stream": False,
            "messages": [{"role": "user", "content": request.input_text}],
            "max_tokens": self._settings.global_qa_max_output_tokens,
            "thinking": {"type": "enabled" if thinking else "disabled"},
            "response_format": {"type": "json_object"},
        }
        if thinking:
            body["reasoning_effort"] = effort
        return self._send(request, QwenRoute(MODEL, thinking), ENDPOINT, body, "deepseek")


class TutorGateway:
    """No cross-provider retry. Only the two explicitly enabled text routes can leave Bailian."""

    def __init__(self, settings: Settings, secret: SecretStr):
        if (
            not settings.direct_tutor_enabled
            or secret.get_secret_value() == settings.resolved_model_api_key
        ):
            raise ModelGatewayConfigurationError("A separate official key is required.")
        self.reading = settings.global_qa_official_reading
        self.complex_effort = settings.global_qa_official_complex
        self.direct = DeepSeekFlash(settings, secret)
        try:
            self.bailian = QwenModelGateway(settings)
        except Exception:
            self.direct.close()
            raise

    def generate(self, request: ModelRequest) -> ModelResponse:
        if request.purpose == "global_course_qa_complex":
            effort = self.reading if request.reading else self.complex_effort
            if effort != "disabled":
                if (
                    request.image is not None
                    or not request.before_dispatch
                    or not request.on_dispatch
                ):
                    raise ModelGatewayError("direct_route_unavailable")
                return self.direct.complete(request, effort)
        return self.bailian.generate(request)

    def close(self) -> None:
        try:
            self.direct.close()
        finally:
            self.bailian.close()
