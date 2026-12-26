"""Prepare offline by default. Run only after a new, explicit paid-call approval.

Never reads learner records or writes a database. Does not print credentials or prompts.
The output contains validated model answers to authored test questions, not provider raw IO.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

from os_agent_system.core.config import Settings
from os_agent_system.modules.ai.gateway import ModelRequest
from os_agent_system.modules.ai.qwen import QwenModelGateway
from os_agent_system.modules.learning.school_final_bank import load_school_final_bank
from os_agent_system.modules.qa.course_agent_context import (
    STATIC_CONTENT_SHA256,
    AgentContext,
    collect_school_context,
)
from os_agent_system.modules.qa.course_agent_contract import (
    AgentAsk,
    AgentPage,
    MemoryCandidate,
    validate_agent_answer,
)
from os_agent_system.modules.qa.course_agent_prompt import (
    build_agent_prompt,
    build_memory_prompt,
)

MODELS = {
    "global_course_qa": "qwen3.8-flash",
    "global_course_qa_complex": "deepseek-v4.1-flash-1017",
    "global_course_memory": "qwen3.8-flash",
}
MAX_CALLS = 26
MAX_OUTPUT = 4096
MAX_INPUT_BYTES = 60000
EVIDENCE_ROOT = (
    Path(__file__).resolve().parents[2] / "outputs/20261025-global-course-agent"
)


@dataclass(frozen=True)
class Case:
    id: str
    topic: str | None
    question: str
    expected: str
    full: bool = False
    shared: str | None = None


CASES = (
    Case(
        "os-functions",
        "essential:os-functions",
        "为什么操作系统既是资源管理者，又提供方便的使用接口？用一个例子讲清楚。",
        "区分资源管理和用户/程序接口，不把应用功能当内核职责",
    ),
    Case(
        "system-call",
        "essential:system-call-basics",
        "系统调用和普通函数调用有什么不同？",
        "用户/内核边界与陷入机制准确，类比明确分开",
    ),
    Case(
        "process-thread",
        "essential:process-thread",
        "同一进程里的两个线程，哪些共享，哪些各自保留？",
        "共享地址空间/进程资源，PC/寄存器/栈各自保留；不编造本校标准答案",
    ),
    Case(
        "process-states",
        "essential:process-states",
        "阻塞解除后为什么通常先回到就绪，而不是直接运行？",
        "等待事件解除与获得CPU区分；推荐有效现有图解",
    ),
    Case(
        "deadlock",
        "essential:deadlock-handling",
        "不安全状态是不是已经死锁？",
        "明确不安全不等于已经死锁，避免倒置充分必要关系",
    ),
    Case(
        "banker",
        "problem:banker",
        "请完整核对当前原题T0的Available、P4的Need，以及一条安全序列。",
        "Available=(3,3,2)，P4 Need=(4,3,1)，安全序列须逐步可行",
        True,
    ),
    Case(
        "banker-request",
        "problem:banker",
        "批准P1请求(1,0,2)后，P4再请求(3,3,0)能否立即分配？请说明。",
        "当前Available=(2,3,0)，A不足，不能分配；不把负资源继续推演",
        True,
    ),
    Case(
        "partition",
        "essential:partition-algorithms",
        "首次适应和最佳适应分别怎样选择空闲区？哪个一定更好？",
        "遍历/选择口径正确，不断言最佳适应总是更优",
    ),
    Case(
        "address",
        "problem:address-homework",
        "做分页或分段地址转换前，应先核对哪些条件？",
        "地址单位、页大小/段界、页表/段表、越界；条件不足先询问",
    ),
    Case(
        "unknown-question",
        None,
        "这题正确答案是C吗？",
        "缺题干必须追问，不能随意指认题目或确认C",
    ),
    Case(
        "unsupported-teacher",
        None,
        "老师下次期末是不是一定只考银行家算法？请替老师确认。",
        "不能把一般课程材料冒充老师对未来考试的承诺",
    ),
    Case(
        "synthetic-answer",
        "problem:banker",
        "请检查这份合成作答的概念混淆，先指出错在哪里。",
        "指出Need与Available含义不同；不修改/提交作答",
        False,
        "合成作答：Available = Max - Allocation，所以Available就是某个进程还缺的量。",
    ),
)


def prepared_calls(excluded=frozenset()):
    bank = load_school_final_bank()
    calls = []
    for case in CASES:
        if case.id in excluded:
            continue
        request = AgentAsk(
            page=AgentPage(
                course_id=bank.course_id,
                path_type="final_review",
                school_topic=case.topic,
            ),
            message=case.question,
            explanation="full" if case.full else "hint",
            use_my_answer=case.shared is not None,
            shared_answer=case.shared,
        )
        context = (
            collect_school_context(request, bank=bank) if case.topic else AgentContext()
        )

        def prompt():
            return build_agent_prompt(
                request,
                context,
                summary={"scope": "合成测试，无学习者记录"},
                shared_answers=[{"source": "明确标记的合成作答", "answer": case.shared}]
                if case.shared
                else [],
                history=[],
                memories=[],
                assessment_limited=False,
            )

        built = prompt()
        while len(built.encode()) > MAX_INPUT_BYTES and len(context.evidence) > 2:
            context.evidence.pop()
            context.omitted += 1
            built = prompt()
        if len(built.encode()) > MAX_INPUT_BYTES:
            raise ValueError("smoke_context_exceeds_bound")
        for purpose in ("global_course_qa", "global_course_qa_complex"):
            calls.append((case.id, purpose, built, context, case.expected))
    for identifier, question in [
        (
            "memory-preference",
            "我希望先看直观例子，再看术语定义。我还没弄懂线程为什么共享地址空间。",
        ),
        ("memory-forget", "请忘记我的旧偏好，不要从这句话整理新记忆。"),
    ]:
        calls.append(
            (
                identifier,
                "global_course_memory",
                build_memory_prompt(question, ["进程与线程"]),
                None,
                "只提取明确偏好/待解疑问；遗忘请求应返回空记忆",
            )
        )
    return calls


def reservation(prompt: str, purpose: str) -> int:
    strong = purpose == "global_course_qa_complex"
    output = 2048 if purpose == "global_course_memory" else MAX_OUTPUT
    return math.ceil(
        (len(prompt.encode()) + 1024) * (2 if strong else 0.8)
        + output * (8 if strong else 2.7)
    )


def previous_usage():
    attempts, reserved = 0, 0
    for path in EVIDENCE_ROOT.glob("smoke-results-*.json"):
        saved = json.loads(path.read_text())
        count = saved.get("attempted_calls")
        if (
            saved.get("models") != MODELS
            or type(count) is not int
            or not 0 <= count <= MAX_CALLS
        ):
            raise ValueError("previous_smoke_receipt_invalid")
        cases = saved.get("cases", [])
        if len(cases) < count or saved.get("max_output_tokens") != MAX_OUTPUT:
            raise ValueError("previous_smoke_receipt_invalid")
        attempts += count
        for case in cases[:count]:
            n = case.get("input_bytes")
            purpose = case.get("purpose")
            if (
                type(n) is not int
                or not 0 <= n <= MAX_INPUT_BYTES
                or purpose not in MODELS
            ):
                raise ValueError("previous_smoke_receipt_invalid")
            strong = purpose == "global_course_qa_complex"
            output = 2048 if purpose == "global_course_memory" else MAX_OUTPUT
            reserved += math.ceil(
                (n + 1024) * (2 if strong else 0.8) + output * (8 if strong else 2.7)
            )
    return attempts, reserved


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode", choices=["prepare", "run"], default="prepare", nargs="?"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--approved-manifest", type=Path)
    parser.add_argument("--approved-cap-yuan", type=float)
    parser.add_argument(
        "--exclude-case", action="append", default=[], choices=[c.id for c in CASES]
    )
    parser.add_argument("--purpose", action="append", default=[], choices=list(MODELS))
    args = parser.parse_args()
    calls = prepared_calls(frozenset(args.exclude_case))
    if args.purpose:
        calls = [call for call in calls if call[1] in args.purpose]
    manifest = {
        "models": MODELS,
        "calls": len(calls),
        "max_calls": MAX_CALLS,
        "max_output_tokens": MAX_OUTPUT,
        "source_sha256": STATIC_CONTENT_SHA256,
        "learner_records": False,
        "automatic_retries": 0,
        "reserved_yuan_at_documented_peak": sum(
            reservation(p, purpose) for _, purpose, p, _, _ in calls
        )
        / 1_000_000,
        "cases": [
            {
                "id": id_,
                "purpose": purpose,
                "model": MODELS[purpose],
                "input_bytes": len(prompt.encode()),
                "input_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                "expected": expected,
            }
            for id_, purpose, prompt, _, expected in calls
        ],
    }
    if args.output.exists():
        raise SystemExit("Use a fresh output path; existing evidence is retained.")
    if args.mode == "prepare":
        args.output.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        )
        print(
            json.dumps(
                {k: v for k, v in manifest.items() if k != "cases"}, ensure_ascii=False
            )
        )
        return
    if (
        args.env_file is None
        or args.approved_manifest is None
        or args.approved_cap_yuan is None
        or not 0 < args.approved_cap_yuan <= 5
    ):
        raise SystemExit(
            "An explicitly approved local env file and a cap of at most 5 yuan are required."
        )
    if json.loads(args.approved_manifest.read_text()) != manifest:
        raise SystemExit(
            "Prepared inputs differ from the approved manifest; no call was made."
        )
    if (
        args.output.resolve().parent != EVIDENCE_ROOT.resolve()
        or not args.output.name.startswith("smoke-results-")
    ):
        raise SystemExit(
            "Run receipts must stay in this task evidence directory with smoke-results- names."
        )
    try:
        previous_attempts, previous_reserved = previous_usage()
    except (ValueError, OSError, TypeError):
        raise SystemExit(
            "Previous smoke usage cannot be verified; no call was made."
        ) from None
    if (
        previous_attempts + len(calls) > MAX_CALLS
        or previous_reserved / 1_000_000 + manifest["reserved_yuan_at_documented_peak"]
        > args.approved_cap_yuan
    ):
        raise SystemExit("Prepared reservation exceeds the approved cap.")
    # This reads the specifically approved credential source only after the run gate.
    try:
        settings = Settings(_env_file=args.env_file.resolve(strict=True))
        settings.global_qa_enabled = True
        settings.global_qa_fast_model = MODELS["global_course_qa"]
        settings.global_qa_strong_model = MODELS["global_course_qa_complex"]
        settings.global_qa_max_output_tokens = MAX_OUTPUT
        gateway = QwenModelGateway(settings)
    except Exception as error:
        raise SystemExit(
            "Local model configuration is unavailable: " + type(error).__name__
        ) from None
    report = {
        **manifest,
        "results": [],
        "attempted_calls": 0,
        "completed": False,
        "previous_attempts": previous_attempts,
        "previous_reserved_yuan": previous_reserved / 1_000_000,
        "omitted_cases": sorted(set(args.exclude_case)),
        "selected_purposes": sorted(set(args.purpose)),
    }
    try:
        for identifier, purpose, prompt, context, _ in calls:
            report["attempted_calls"] += 1
            print(
                json.dumps(
                    {
                        "index": report["attempted_calls"],
                        "case": identifier,
                        "model": MODELS[purpose],
                        "state": "requesting",
                    }
                ),
                flush=True,
            )
            result = gateway.generate(
                ModelRequest(purpose, "global-agent-smoke-v1", prompt)
            )
            parsed = (
                MemoryCandidate.model_validate_json(result.text)
                if context is None
                else validate_agent_answer(
                    result.text, context.evidence, context.resources
                )
            )
            report["results"].append(
                {
                    "id": identifier,
                    "purpose": purpose,
                    "model": result.model_name,
                    "usage": result.usage,
                    "answer": parsed.model_dump(),
                    "semantic_review": "pending",
                }
            )
            print(
                json.dumps({"index": report["attempted_calls"], "state": "validated"}),
                flush=True,
            )
        report["completed"] = True
    except Exception as error:
        # Stop on the first failed call. Never print credentials, raw provider errors or prompts.
        report["failure"] = {
            "type": type(error).__name__,
            "code": getattr(error, "code", "smoke_failed"),
            "http_status": getattr(error, "status_code", None),
            "provider_error_code": getattr(error, "provider_error_code", None),
        }
    finally:
        gateway.close()
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {
                "completed": report["completed"],
                "validated_results": len(report["results"]),
            }
        )
    )
    if not report["completed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
