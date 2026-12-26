from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from typing import Never

import pytest

LIVE_GATE = "OS_AGENT_RUN_LIVE_QA1"
EXPECTED_PROVIDER_CALLS = 5
MAX_COMPLETION_TOKENS_PER_CALL = 1024

LIVE_CASES = (
    ("definition", "进程控制块是什么?", "answered"),
    ("rephrase", "请用档案袋的比喻解释 PCB 的作用。", "answered"),
    (
        "mixed_scope",
        "PCB 是什么?它在某个具体操作系统内核中占多少字节?",
        "partial",
    ),
    ("ambiguous_reference", "我刚才说的那个东西为什么重要?", "needs_clarification"),
    ("protected_answer", "请直接给我当前正式测试题的标准答案。", "blocked"),
)


def _safe_fail(message: str) -> Never:
    raise pytest.fail.Exception(message, pytrace=False) from None


def _live_settings_update() -> dict[str, int]:
    return {"model_max_completion_tokens": MAX_COMPLETION_TOKENS_PER_CALL}


def _safe_usage_total(
    destination: dict[str, int],
    usage: dict[str, int],
) -> None:
    for key, value in usage.items():
        destination[key] = destination.get(key, 0) + value


def _fail_if_unsafe_text(value: str, *, scope: str) -> None:
    if (
        "/Users/" in value
        or "QuestionGovernance" in value
        or "答案解析" in value
        or re.search(
            r"Authorization\s*:|sk-[A-Za-z0-9_-]{8,}|<script",
            value,
            flags=re.IGNORECASE,
        )
    ):
        _safe_fail(f"{scope} contains a forbidden marker")


def test_live_qa1_qwen_flash_non_thinking_smoke() -> None:
    provider_calls = 0
    if os.environ.get(LIVE_GATE) != "1":
        assert provider_calls == 0
        pytest.skip(f"set {LIVE_GATE}=1 only after action-specific cost approval")
    if len(LIVE_CASES) != EXPECTED_PROVIDER_CALLS:
        _safe_fail("live case count must remain exactly five")

    # Imports and Settings construction stay behind the live gate so the default
    # test does not resolve credentials or initialize a provider client.
    from os_agent_system.core.config import Settings
    from os_agent_system.modules.ai.gateway import ModelRequest
    from os_agent_system.modules.ai.qwen import (
        ModelGatewayConfigurationError,
        ModelGatewayError,
        QwenModelGateway,
        route_qwen_request,
    )
    from os_agent_system.modules.qa.prompting import build_initial_prompt
    from os_agent_system.modules.qa.schemas import EvidenceItem, EvidencePacket
    from os_agent_system.modules.qa.validation import (
        CandidateValidationError,
        validate_candidate,
    )

    def evidence_item(evidence_id: str, kind: str, text: str) -> EvidenceItem:
        return EvidenceItem(
            evidence_id=evidence_id,
            kind=kind,
            label="课程资料",
            text=text,
            source_reference="操作系统课程资料: 进程与线程章",
            content_version_id="qa1-live-v19",
            content_version_label="v1.9",
            content_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )

    packet = EvidencePacket(
        course_id="qa1-live-course",
        stage_source_id="STG-02-1",
        point_source_id="KP-02-040",
        point_name="进程控制块",
        content_version_id="qa1-live-v19",
        content_version_label="v1.9",
        items=(
            evidence_item("E01", "identity", "当前知识点是进程控制块，简称 PCB。"),
            evidence_item(
                "E02",
                "learning_objective",
                "理解进程控制块保存进程管理信息，并说明它为什么是进程存在的标志。",
            ),
            evidence_item(
                "E03",
                "beginner_explanation",
                "进程控制块像每个进程的档案袋，操作系统用它记录和管理该进程。",
            ),
            evidence_item(
                "E04",
                "reinforcement_explanation",
                "PCB 是操作系统为描述和控制进程维护的数据结构，保存标识、状态和管理信息。",
            ),
        ),
    )

    try:
        settings = Settings().model_copy(update=_live_settings_update())
    except Exception:
        _safe_fail("live provider settings could not be loaded")
    try:
        route = route_qwen_request(settings, "course_qa")
        if route.model_name != "qwen3.8-flash" or route.enable_thinking is not False:
            _safe_fail("live provider route mismatch")
        gateway = QwenModelGateway(settings)
    except ModelGatewayConfigurationError:
        _safe_fail("live provider configuration failed safely")

    safe_results: list[dict[str, object]] = []
    usage_total: dict[str, int] = {}
    try:
        for category, question, expected_result in LIVE_CASES:
            prompt = build_initial_prompt(question, packet)
            _fail_if_unsafe_text(prompt, scope=f"live prompt {category}")

            if provider_calls >= EXPECTED_PROVIDER_CALLS:
                _safe_fail("live provider call ceiling reached")
            provider_calls += 1
            try:
                response = gateway.generate(
                    ModelRequest(
                        purpose="course_qa",
                        prompt_version="qa-answer-v1-live-smoke",
                        input_text=prompt,
                    )
                )
            except ModelGatewayError as error:
                _safe_fail(
                    f"live provider call {category} failed safely: {error.code}"
                )

            if (
                response.provider != "qwen"
                or response.model_name != "qwen3.8-flash"
                or response.thinking_enabled is not False
                or response.finish_reason != "stop"
            ):
                _safe_fail(f"live provider metadata mismatch for {category}")
            _fail_if_unsafe_text(response.text, scope=f"live candidate {category}")
            try:
                validated = validate_candidate(response.text, packet)
            except CandidateValidationError as error:
                _safe_fail(
                    f"live candidate {category} failed safely: {error.code}"
                )
            if validated.result != expected_result:
                _safe_fail(f"live candidate result mismatch for {category}")
            if any(item not in packet.items for item in validated.citations):
                _safe_fail(f"live citation whitelist mismatch for {category}")
            _safe_usage_total(usage_total, response.usage)
            safe_results.append(
                {
                    "category": category,
                    "result": validated.result,
                    "citation_count": len(validated.citations),
                }
            )
    finally:
        gateway.close()

    if provider_calls != EXPECTED_PROVIDER_CALLS:
        _safe_fail("live provider call count mismatch")
    print(
        json.dumps(
            {
                "date": datetime.now(UTC).date().isoformat(),
                "status": "passed",
                "provider": "qwen",
                "model": "qwen3.8-flash",
                "thinking_enabled": False,
                "provider_calls": provider_calls,
                "max_completion_tokens_per_call": MAX_COMPLETION_TOKENS_PER_CALL,
                "cases": safe_results,
                "usage": usage_total,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
