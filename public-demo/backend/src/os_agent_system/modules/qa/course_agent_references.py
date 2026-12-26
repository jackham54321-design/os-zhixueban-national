"""Retained reference experiment. Not wired into the default answer prompt after evaluation."""

# ruff: noqa: RUF001
from __future__ import annotations

import re
from typing import Any

from os_agent_system.modules.qa.course_agent_context import AgentContext

_SEMAPHORE_QUESTION = re.compile(
    r"信号量|semaphore|初值|负值|负数|[PV]\s*(?:操作|之后|以后|先|后|\()", re.I
)
_STDIO_QUESTION = re.compile(r"printf|stdout|stdio|fflush|(?:无|行|全)缓冲", re.I)


def checked_general_references(
    question: str, context: AgentContext, *, assessment_limited: bool
) -> list[dict[str, Any]]:
    if assessment_limited or not context.evidence:
        return []
    authorized_text = "\n".join(item.label + "\n" + item.text for item in context.evidence)
    references = []
    if _SEMAPHORE_QUESTION.search(question) and re.search(
        r"信号量|semaphore", authorized_text, re.I
    ):
        references.append(
            {
                "id": "general-semaphore-counting",
                "version": "2026-10-28.1",
                "scope": "通用参考，不是本校标准答案或课程证据ID；归入supplement",
                "title": "信号量：先说清计数约定",
                "text": (
                    "初值表示起初可用的资格或已发生的事件数。等待尚未发生的前驱事件时，初值为0。\n"
                    "经典带符号约定：P先减1，结果为负就等待；V加1，有等待者时唤醒一名。"
                    "例如一个后继先等待：初始0 → P后-1并等待 → 前驱V后0并唤醒。"
                    "因此被唤醒不要求计数先变成1，也不代表立刻获得CPU。\n"
                    "另一些实现把等待者另行管理，计数不降到负数；Linux的sem_getvalue在有等待者时返回0。"
                    "两种约定不能混画同一条计数轨迹，须按题设或先声明采用哪一种。"
                ),
                "sources": [
                    {
                        "title": "OSTEP Chapter 31, sections 31.1, 31.3 and 31.8",
                        "url": "https://pages.cs.wisc.edu/~remzi/OSTEP/threads-sema.pdf",
                    },
                    {
                        "title": "Linux man-pages: sem_getvalue",
                        "url": "https://man7.org/linux/man-pages/man3/sem_getvalue.3.html",
                    },
                ],
            }
        )
    if _STDIO_QUESTION.search(question) and re.search(
        r"系统调用|库函数|stdio|printf|缓冲", authorized_text, re.I
    ):
        references.append(
            {
                "id": "general-stdio-buffering",
                "version": "2026-10-28.1",
                "scope": "通用C库参考，不是本校标准答案或课程证据ID；归入supplement",
                "title": "printf：先看缓冲模式，再谈何时写出",
                "text": (
                    "printf是C库格式化输出函数，不能把它与底层write调用次数固定成一对一。\n"
                    "| 模式 | 关键条件 |\n|---|---|\n"
                    "| 无缓冲 | 字符尽快传出，不需要等待换行或缓冲区满 |\n"
                    "| 行缓冲 | 写入换行可触发刷新；这是行缓冲的条件 |\n"
                    "| 全缓冲 | 不因每个换行自动刷新 |\n"
                    "缓冲满、显式fflush、关闭流或正常exit等也可触发刷新。"
                    "具体底层调用次数还取决于实现、数据和流状态，不能猜恰好一次。"
                ),
                "sources": [
                    {
                        "title": "GNU C Library: Formatted Output Functions",
                        "url": "https://sourceware.org/glibc/manual/latest/html_node/Formatted-Output-Functions.html",
                    },
                    {
                        "title": "GNU C Library: Buffering Concepts",
                        "url": "https://sourceware.org/glibc/manual/latest/html_node/Buffering-Concepts.html",
                    },
                    {
                        "title": "GNU C Library: Flushing Buffers",
                        "url": "https://sourceware.org/glibc/manual/latest/html_node/Flushing-Buffers.html",
                    },
                ],
            }
        )
    return references
