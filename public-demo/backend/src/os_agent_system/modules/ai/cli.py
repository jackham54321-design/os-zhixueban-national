from __future__ import annotations

import argparse
import json
import sys

from os_agent_system.core.config import get_settings
from os_agent_system.modules.ai.gateway import ModelRequest
from os_agent_system.modules.ai.qwen import (
    QWEN_PURPOSES,
    ModelGatewayConfigurationError,
    ModelGatewayError,
    QwenModelGateway,
    build_model_gateway,
    route_qwen_request,
    validate_qwen_api_base,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="os-agent-model",
        description="Inspect or smoke-test the configured model gateway without exposing its key.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("check", help="Validate local model configuration without a network call")
    probe = subparsers.add_parser("probe", help="Make one explicit billable provider request")
    probe.add_argument("--purpose", choices=QWEN_PURPOSES, default="course_qa")
    probe.add_argument("--input", default="仅回复 OK")
    return parser


def main() -> None:
    arguments = build_parser().parse_args()
    settings = get_settings()
    if arguments.command == "check":
        routes = {}
        approved_api_base = ""
        configuration_error = None
        if settings.model_provider == "qwen":
            try:
                approved_api_base = validate_qwen_api_base(settings.model_api_base)
                routes = {
                    purpose: {
                        "model": route_qwen_request(settings, purpose).model_name,
                        "enable_thinking": route_qwen_request(
                            settings, purpose
                        ).enable_thinking,
                    }
                    for purpose in QWEN_PURPOSES
                }
            except ModelGatewayConfigurationError as error:
                configuration_error = str(error)
        ready = configuration_error is None and settings.model_ready
        print(
            json.dumps(
                {
                    "provider": settings.model_provider,
                    "ready": ready,
                    "api_base": approved_api_base,
                    "configuration_error": configuration_error,
                    "routes": routes,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        if not ready:
            sys.exit(2)
        return

    if arguments.command != "probe":
        raise AssertionError(f"Unexpected command: {arguments.command}")

    gateway: QwenModelGateway | None = None
    try:
        built = build_model_gateway(settings)
        if not isinstance(built, QwenModelGateway):
            raise ModelGatewayConfigurationError("The configured provider cannot run a Qwen probe.")
        gateway = built
        response = gateway.generate(
            ModelRequest(
                purpose=arguments.purpose,
                prompt_version="local-smoke-v1",
                input_text=arguments.input,
            )
        )
    except (ModelGatewayConfigurationError, ModelGatewayError) as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error": str(error),
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        sys.exit(2)
    finally:
        if gateway is not None:
            gateway.close()

    print(
        json.dumps(
            {
                "status": "ok",
                "provider": response.provider,
                "model": response.model_name,
                "enable_thinking": response.thinking_enabled,
                "finish_reason": response.finish_reason,
                "request_id": response.request_id,
                "text": response.text,
                "usage": response.usage,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
