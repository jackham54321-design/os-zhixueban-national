from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx2 as httpx

from os_agent_system.core.config import (
    Settings,
    approved_qwen_api_base,
    valid_qwen_api_key,
)
from os_agent_system.modules.ai.gateway import (
    DisabledModelGateway,
    ModelGateway,
    ModelRequest,
    ModelResponse,
)


@dataclass(frozen=True)
class QwenRoute:
    model_name: str
    enable_thinking: bool


@dataclass(frozen=True)
class QwenRouteSpec:
    model_role: str
    enable_thinking: bool


QWEN_ROUTE_SPECS = {
    "course_qa": QwenRouteSpec("base", False),
    "knowledge_explanation": QwenRouteSpec("base", False),
    "wrong_answer_analysis": QwenRouteSpec("base", True),
    "exam_answer_feedback": QwenRouteSpec("base", True),
    "short_answer_grading": QwenRouteSpec("base", True),
    "algorithm_problem_solving": QwenRouteSpec("base", True),
    "tag_extraction": QwenRouteSpec("fast", False),
    "knowledge_classification": QwenRouteSpec("fast", False),
    "keyword_generation": QwenRouteSpec("fast", False),
    "disputed_answer_review": QwenRouteSpec("strong", True),
    "complex_integrated_review": QwenRouteSpec("strong", True),
}
QWEN_PURPOSES = tuple(QWEN_ROUTE_SPECS)
GLOBAL_QA_PURPOSES = {
    "global_course_qa": ("global_qa_fast_model", False),
    "global_course_qa_complex": ("global_qa_strong_model", True),
    "global_course_memory": ("global_qa_fast_model", False),
}


class ModelGatewayConfigurationError(RuntimeError):
    """Raised before a provider request when local model configuration is invalid."""


class ModelGatewayError(RuntimeError):
    """Sanitized provider failure that never includes credentials or response bodies."""

    def __init__(
        self, code: str, status_code: int | None = None, *, provider_error_code: str | None = None
    ) -> None:
        message = code if status_code is None else f"{code} (HTTP {status_code})"
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.provider_error_code = provider_error_code


_PUBLIC_ACCESS_ERROR_CODES = frozenset(
    {
        "AccessDenied",
        "access_denied",
        "AccessDenied.Unpurchased",
        "Model.AccessDenied",
        "App.AccessDenied",
        "Workspace.AccessDenied",
        "Endpoint.AccessDenied",
        "AllocationQuota.FreeTierOnly",
        "Arrearage",
        "InvalidApiKey",
        "invalid_api_key",
        "ModelNotFound",
        "model_not_found",
        "ModelNotOpen",
        "InvalidEndpointOrModel.ModelIDAccessDisabled",
        "InvalidEndpointOrModel.NotFound",
        "UnsupportedModel",
    }
)


_BENCHMARK_ERROR_CODES = frozenset({
    "1113", "1302", "1305", "1308", "1309", "1310", "1311", "1313",
    "1314", "1315", "1316", "1317", "1318", "1319", "1320", "1321",
    "401001", "401002", "401003", "401004", "401005",
})


def _public_access_error_code(response: httpx.Response, *, benchmark: bool = False) -> str | None:
    # Preserve a known diagnostic category, never a provider message or arbitrary echoed value.
    if len(response.content) > 16384:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    detail = payload.get("error", payload)
    candidate = detail.get("code") if isinstance(detail, dict) else None
    if benchmark and type(candidate) in (str, int) and str(candidate) in _BENCHMARK_ERROR_CODES:
        return str(candidate)
    return (
        candidate
        if isinstance(candidate, str) and candidate in _PUBLIC_ACCESS_ERROR_CODES
        else None
    )


def route_qwen_request(settings: Settings, purpose: str) -> QwenRoute:
    normalized = purpose.strip()
    if normalized in GLOBAL_QA_PURPOSES:
        if not settings.global_qa_enabled:
            raise ModelGatewayConfigurationError("Global course QA is disabled.")
        field, thinking = GLOBAL_QA_PURPOSES[normalized]
        model = getattr(settings, field)
        expected = "deepseek-v4.1-flash-1017" if thinking else "qwen3.8-flash"
        if normalized == "global_course_memory" and model in (
            "qwen4-max", "deepseek-v4.1-flash-1017"
        ):
            return QwenRoute("qwen3.8-flash", False)
        if normalized == "global_course_qa" and model in ("qwen4-max", "deepseek-v4.1-flash-1017"):
            return QwenRoute(model, False)
        if model != expected:
            raise ModelGatewayConfigurationError("Global course QA model is not approved.")
        return QwenRoute(model, thinking)
    try:
        spec = QWEN_ROUTE_SPECS[normalized]
    except KeyError:
        raise ModelGatewayConfigurationError(
            f"Unsupported model purpose: {normalized or '<empty>'}"
        ) from None
    models = {
        "base": settings.model_base_model,
        "fast": settings.model_fast_model,
        "strong": settings.model_strong_model,
    }
    return QwenRoute(models[spec.model_role], spec.enable_thinking)


def validate_qwen_api_base(value: str) -> str:
    """Return an approved base URL without ever reflecting an unsafe value."""
    approved = approved_qwen_api_base(value)
    if approved is None:
        raise ModelGatewayConfigurationError(
            "Qwen API base is not the approved Alibaba Cloud compatible endpoint."
        )
    return approved


class _ChatTransport:
    """Shared dispatch lock, single HTTP request and strict response parser."""

    def __init__(self, settings: Settings, api_key: str, client: httpx.Client | None) -> None:
        self._settings = settings
        self._api_key = api_key
        self._client = client or httpx.Client(
            timeout=settings.model_timeout_seconds,
            trust_env=False,
            http2=False,
        )
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _send(
        self, request: ModelRequest, route: QwenRoute, endpoint: str,
        request_payload: dict[str, Any], provider: str,
    ) -> ModelResponse:
        if request.before_dispatch is not None:
            # Guarded sends rely on a verified synchronous HTTP/1.1 trace. An
            # injected transport can omit trace callbacks and must fail closed.
            from importlib.metadata import PackageNotFoundError, version

            try:
                verified_transport = (
                    self._owns_client
                    and version("httpx2") == "2.12.0"
                    and version("httpcore2") == "2.12.0"
                )
            except PackageNotFoundError:
                verified_transport = False
            if not verified_transport or request.on_dispatch is None:
                raise ModelGatewayError("provider_dispatch_guard_unavailable")
        dispatch_started = False

        def dispatch_trace(name: str, _info: dict[str, Any]) -> None:
            nonlocal dispatch_started
            if (
                request.before_dispatch is not None
                and name == "http11.send_request_headers.started"
            ):
                if dispatch_started:
                    raise ModelGatewayError("provider_dispatch_repeated")
                request.before_dispatch()
                dispatch_started = True
            if request.on_dispatch is not None and name in {
                "http11.send_request_headers.failed",
                "http11.send_request_body.complete",
                "http11.send_request_body.failed",
                "http2.send_request_headers.failed",
                "http2.send_request_body.complete",
                "http2.send_request_body.failed",
            }:
                request.on_dispatch()

        timeout: float | httpx.Timeout = self._settings.model_timeout_seconds
        extensions: dict[str, Any] | None = None
        if request.on_dispatch is not None:
            # The gate covers connect/write, not waiting for the model response.
            bounded = min(self._settings.model_timeout_seconds, 5.0)
            timeout = httpx.Timeout(
                self._settings.model_timeout_seconds, connect=bounded, write=bounded, pool=bounded
            )
            extensions = {"trace": dispatch_trace}
        try:
            response = self._client.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
                json=request_payload,
                timeout=timeout,
                extensions=extensions,
            )
            response.raise_for_status()
        except httpx.TimeoutException:
            raise ModelGatewayError("provider_timeout") from None
        except httpx.HTTPStatusError as error:
            raise ModelGatewayError(
                "provider_http_error",
                status_code=error.response.status_code,
                provider_error_code=_public_access_error_code(
                    error.response, benchmark=provider == "benchmark"
                ),
            ) from None
        except httpx.RequestError:
            raise ModelGatewayError("provider_unreachable") from None
        finally:
            if request.on_dispatch is not None:
                request.on_dispatch()

        if response.headers.get("x-dashscope-partialresponse", "").lower() == "true":
            raise ModelGatewayError("provider_partial_response")

        try:
            payload: Any = response.json()
        except ValueError:
            raise ModelGatewayError("provider_invalid_json") from None
        choice = _first_choice(payload)
        if provider == "benchmark" and payload.get("model") != route.model_name:
            raise ModelGatewayError("provider_model_mismatch")
        if provider == "deepseek" and payload.get("model") not in {
            "deepseek-flash", "deepseek-v4.1-flash-1214",
        }:
            raise ModelGatewayError("provider_model_mismatch")
        finish_reason = choice.get("finish_reason")
        if not isinstance(finish_reason, str):
            raise ModelGatewayError("provider_invalid_response")
        if finish_reason != "stop":
            raise ModelGatewayError("provider_incomplete_response")
        message = choice.get("message")
        if not isinstance(message, dict):
            raise ModelGatewayError("provider_invalid_response")
        text = message.get("content")
        if text is None:
            text = ""
        if not isinstance(text, str):
            raise ModelGatewayError("provider_invalid_response")
        reasoning = message.get("reasoning_content")
        if reasoning is not None and not isinstance(reasoning, str):
            raise ModelGatewayError("provider_invalid_response")

        return ModelResponse(
            text=text,
            citations=(),
            no_hit=not bool(text.strip()),
            provider=provider,
            model_name=route.model_name,
            thinking_enabled=route.enable_thinking,
            reasoning_text=reasoning if provider == "qwen" else None,
            usage=_flatten_numeric_usage(payload),
            finish_reason=finish_reason,
            request_id=_provider_request_id(payload, response),
        )



class QwenModelGateway(_ChatTransport):
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        if settings.model_provider != "qwen":
            raise ModelGatewayConfigurationError("Qwen gateway requires model_provider=qwen.")
        self._api_base = validate_qwen_api_base(settings.model_api_base)
        if not all(
            (
                settings.model_base_model,
                settings.model_fast_model,
                settings.model_strong_model,
            )
        ):
            raise ModelGatewayConfigurationError("Qwen requires base, fast, and strong model IDs.")
        api_key = settings.resolved_model_api_key
        if not api_key:
            raise ModelGatewayConfigurationError("Qwen requires an API key.")
        if not valid_qwen_api_key(api_key):
            raise ModelGatewayConfigurationError("Qwen API key format is invalid.")
        super().__init__(settings, api_key, client)

    def generate(self, request: ModelRequest) -> ModelResponse:
        route = route_qwen_request(self._settings, request.purpose)
        if request.image is not None and request.purpose == "global_course_qa":
            route = QwenRoute("qwen3.8-flash", False)
        endpoint = f"{self._api_base}/chat/completions"
        request_payload: dict[str, Any] = {
            "model": route.model_name,
            "messages": [{"role": "user", "content": request.input_text}],
            "enable_thinking": route.enable_thinking,
            "max_completion_tokens": self._settings.model_max_completion_tokens,
            "stream": False,
        }
        if request.image is not None:
            if (
                request.purpose != "global_course_qa"
                or route.model_name != "qwen3.8-flash"
                or not request.image.startswith("data:image/png;base64,")
            ):
                raise ModelGatewayError("invalid_vision_request")
            request_payload["messages"] = [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": request.image}},
                {"type": "text", "text": request.input_text},
            ]}]
        if route.enable_thinking:
            request_payload["thinking_budget"] = self._settings.model_thinking_budget_tokens
        if request.purpose.strip() in GLOBAL_QA_PURPOSES:
            request_payload["response_format"] = {"type": "json_object"}
            if route.model_name == "deepseek-v4.1-flash-1017":
                request_payload.pop("thinking_budget", None)
                request_payload.pop("max_completion_tokens", None)
                request_payload["max_tokens"] = self._settings.global_qa_max_output_tokens
                if route.enable_thinking:
                    request_payload["reasoning_effort"] = "high"
            else:
                request_payload["max_completion_tokens"] = (
                    min(self._settings.global_qa_max_output_tokens, 2048)
                    if request.purpose.strip() == "global_course_memory"
                    else self._settings.global_qa_max_output_tokens
                )
        return self._send(request, route, endpoint, request_payload, "qwen")


def _first_choice(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ModelGatewayError("provider_invalid_response")
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ModelGatewayError("provider_invalid_response")
    return choices[0]


def _flatten_numeric_usage(payload: Any) -> dict[str, int]:
    if not isinstance(payload, dict) or not isinstance(payload.get("usage"), dict):
        return {}
    flattened: dict[str, int] = {}

    def visit(node: dict[Any, Any], prefix: str = "") -> None:
        for key, value in node.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, dict):
                visit(value, name)
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                flattened[name] = int(value)

    visit(payload["usage"])
    return flattened


def _provider_request_id(payload: Any, response: httpx.Response) -> str | None:
    if isinstance(payload, dict):
        identifier = payload.get("id")
        if isinstance(identifier, str):
            return identifier
    for header in ("x-request-id", "x-dashscope-request-id"):
        value = response.headers.get(header)
        if isinstance(value, str) and value:
            return value
    return None


def build_model_gateway(
    settings: Settings,
    client: httpx.Client | None = None,
) -> ModelGateway:
    if settings.model_provider == "disabled":
        return DisabledModelGateway()
    if settings.model_provider == "qwen":
        if settings.direct_tutor_enabled:
            from .deepseek import TutorGateway

            secret = settings.official_tutor_secret()
            if not secret or client is not None:
                raise ModelGatewayConfigurationError("Direct gateway configuration unavailable.")
            return TutorGateway(settings, secret)
        return QwenModelGateway(settings, client=client)
    raise ModelGatewayConfigurationError(f"Unsupported model provider: {settings.model_provider}")
