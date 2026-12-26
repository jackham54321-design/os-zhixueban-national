"""Scoped retrieval plus contrastive examples, independent of generated prose."""

# ruff: noqa: RUF001
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import urlsplit

from .course_agent_context import AgentContext, static_lessons
from .course_agent_contract import AgentAsk, ImageAsk
from .course_agent_retrieval import (
    BM25Index,
    PreparedSelection,
    RetrievalDocument,
    reciprocal_rank_fusion,
    scope_fingerprint,
    text_sha256,
)
from .lesson_checks import catalog
from .study_tools import BankerProblem, BankerProcess, ReplacementProblem, solve_study_problem
from .tutor_lenses import lenses


@dataclass(frozen=True)
class Distinction:
    anchor: str
    terms: tuple[str, ...]
    contrast: str
    condition: str
    left: str
    right: str
    test: str


RULES = (
    Distinction(
        "01-030",
        ("系统调用", "库函数"),
        "函数调用与进入内核",
        "是否请求了受保护的系统服务",
        "只在本地缓冲区拼接字符串，通常在用户态完成。",
        "请求内核打开文件时，需要系统调用。",
        "把读文件改成读已有的内存副本，还需要进入内核吗？",
    ),
    Distinction(
        "02-041",
        ("就绪", "阻塞", "唤醒"),
        "就绪与阻塞",
        "此刻给它 CPU 能不能继续",
        "读盘尚未完成，给 CPU 也继续不了，仍然阻塞。",
        "读盘已完成且只缺 CPU，进入就绪队列，未必立刻运行。",
        "若只是时间片耗尽，还在等哪一种资源？",
    ),
    Distinction(
        "02-019",
        ("信号量", "P/V", "PV操作"),
        "互斥与事件同步",
        "初始可用许可的数量",
        "保护一个空闲的独占资源时，初值为 1。",
        "等待尚未发生的完成通知时，初值为 0。",
        "缓冲池里已经有两件产品，可取产品数的初值是多少？",
    ),
    Distinction(
        "03-050",
        ("不安全", "安全序列", "银行家"),
        "不安全与已经死锁",
        "最大剩余需求和当前实际请求必须分开",
        "两进程各持有 1，最大各需 3，总量 3。剩余 1，不够保证任一进程获得剩余需求 2。",
        "若两者此刻都未请求资源且仍在运行，就没有相互等待。状态不安全，仍不能推出已经死锁。",
        "若两者此刻都在等待额外 2 个且完成前不会释放，情况有什么不同？",
    ),
    Distinction(
        "03-010",
        ("抢占", "调度时机"),
        "抢占与重新调度",
        "运行者是否仍能继续执行",
        "长任务仍可运行，短任务到达时，非抢占策略不会因此强行换人。",
        "当前任务因等待设备而阻塞，即使非抢占也可重新调度。",
        "如果设备已就绪但当前任务未阻塞呢？",
    ),
    Distinction(
        "04-038",
        ("快表", "TLB"),
        "快表未命中与缺页",
        "检查页表项的驻留状态和访问权限",
        "快表未命中，查页表发现已驻留且允许访问，可继续地址转换。",
        "目标页合法但不在主存，才进入相应的缺页处理。按需分配零页未必读取磁盘。",
        "若该页已驻留但禁止写入，应检查哪一项？",
    ),
    Distinction(
        "05-009",
        ("LRU", "FIFO", "装入顺序"),
        "装入时间与最近访问",
        "命中会不会更新淘汰依据",
        "三个空框，依次访问 1、2、3、1、4。",
        "第 4 次命中页 1，改变最近访问顺序，未改变装入顺序。",
        "把第 4 次访问从 1 改成 3，两个算法还会分歧吗？",
    ),
    Distinction(
        "06-016",
        ("DMA", "中断驱动"),
        "搬运数据与控制传输",
        "区分启动、搬运和完成",
        "逐次中断方式下，CPU 需要进入处理程序搬运数据。",
        "典型 DMA 块传输由控制器搬运。CPU 仍设置参数、启动并处理完成。",
        "块大小变大时，哪一种方式更能减少 CPU 搬运工作？",
    ),
    Distinction(
        "07-018",
        ("硬链接", "符号链接", "软链接"),
        "名字与文件对象",
        "另一个入口指向对象还是路径",
        "同一文件有两个硬链接，删掉一个名字，另一个仍指向原对象。",
        "若另一个是指向被删路径的符号链接，该路径消失后就会悬空。",
        "若重新在原路径建立另一个文件，两种入口分别指向什么？",
    ),
    Distinction(
        "08-032",
        ("SCAN", "扫描调度", "电梯算法"),
        "磁头位置与移动方向",
        "先确认方向和是否到端点",
        "磁头在 50，请求在 20 和 70。向大号磁道移动时先服务 70。",
        "同一组请求，向小号磁道时先服务 20。",
        "如果只给磁头位置、不说明方向，能确定唯一顺序吗？",
    ),
)


def match(query: str) -> list[Distinction]:
    text = query.upper()
    return [row for row in RULES if any(word.upper() in text for word in row.terms)]


# Recognize variations in a lesson already selected by the course service.
# Never use these shorter words alone to select a topic across courses.
EXCERPT_TERMS = {
    "01-037": ("中断", "异常"),
    "02-039": ("程序是", "进程是"),
    "02-016": ("互斥",),
    "02-020": ("前后顺序",),
    "02-043": ("线程共享",),
    "02-046": ("公平", "饥饿"),
    "03-011": ("时间片",),
    "03-033": ("检测",),
    "04-005": ("装入", "链接"),
    "04-032": ("界限", "重定位"),
    "04-019": ("页框",),
    "06-003": ("驱动",),
    "08-020": ("日志", "事务"),
    "08-025": ("寻道", "旋转"),
    "isolation": ("微内核",),
    "boot": ("虚拟机",),
    "migration": ("亲和性", "迁移"),
    "hierarchy": ("高速缓存",),
    "timeline": ("多道",),
    "pipeline": ("单槽",),
}


def teaching_cases(query: str) -> list[Distinction]:
    """Do not broaden automated assertion checking with conversational aliases."""
    text = query.casefold()
    rules = catalog()["rules"]
    found = {row.anchor: row for row in match(query)}
    for code, lens in lenses().items():
        rule = rules[code]
        terms = (*lens.terms, rule["concept"])
        if code == "03-011" and re.search(r"\bRR\b", text, re.ASCII | re.I):
            terms = (*terms, "RR")
        if code not in found and any(term.casefold() in text for term in terms):
            found[code] = Distinction(
                code, terms, rule["concept"], rule["prior"], lens.left, lens.right, rule["transfer"]
            )
    if "阻塞与唤醒" in text and not any(x in text for x in ("就绪", "运行态")):
        found.pop("02-041", None)
    return list(found.values())


class ConceptRetriever:
    """Explicit lexical + ontology mode for the small local course. No vector fallback."""

    def prepare(
        self,
        query: str,
        documents: Sequence[RetrievalDocument],
        *,
        scope: Sequence[str],
        current: str | None = None,
        limit: int = 3,
    ) -> PreparedSelection:
        catalog_data = catalog()
        anchors = catalog_data["anchors"]
        targets = {rule.anchor for rule in match(query)}
        tags = []
        exact = []
        for d in documents:
            key = anchors.get(d.key)
            if key is None:
                continue
            row = catalog_data["rules"][key]
            tags.append(RetrievalDocument(d.key, row["concept"] + " " + row["prior"]))
            if key in targets:
                exact.append(d.key)
        ranks = BM25Index(documents).rank(query)
        concepts = list(dict.fromkeys(exact + BM25Index(tags).rank(query)))
        keys = reciprocal_rank_fusion(ranks, concepts, documents, current=current, limit=limit)
        return PreparedSelection(
            scope_fingerprint(documents, scope), text_sha256(query), tuple(keys)
        )


def contrast(
    request: AgentAsk, context: AgentContext, limited: bool, check: dict[str, Any] | None
) -> dict[str, Any] | None:
    if (
        limited
        or request.page.formal_assessment
        or isinstance(request, ImageAsk)
        or (
            request.use_my_answer
            or request.tool_problem
            or request.prepare_problem
            or request.page.exam_question_id
            or request.page.school_question_id
        )
    ):
        return None
    candidates = teaching_cases(request.message)
    if len(candidates) != 1:
        return None
    rule = candidates[0]
    # A term mentioned in another lesson cannot ground this comparison.
    anchors = catalog()["anchors"]
    paths = set()
    for resource in context.resources:
        if resource.kind != "lesson":
            continue
        path = urlsplit(resource.url).path
        key = path.split("/")[-1]
        if path.startswith("/learn/final/"):
            key = next((r["key"] for r in static_lessons() if r["url"] == path), "")
        if anchors.get(key) == rule.anchor:
            paths.add(path)
    terms = (*rule.terms, *EXCERPT_TERMS.get(rule.anchor, ()))
    allowed = [
        e.id
        for e in context.evidence
        if e.id not in context.heading_evidence_ids
        and urlsplit(e.url).path in paths
        and any(t.upper() in e.text.upper() for t in terms)
    ]
    if not allowed:
        return None
    data = asdict(rule)
    data.pop("terms")
    data["evidence_ids"] = allowed
    if rule.anchor == "03-050":
        problem = BankerProblem(
            kind="banker",
            available=[1],
            processes=[BankerProcess(name=f"P{i}", allocation=[1], maximum=[3]) for i in (0, 1)],
        )
        trace = solve_study_problem(problem)
        if trace["outcome"] != "unsafe":
            return None
        data["calculation"] = trace["summary"]
    if rule.anchor == "05-009":
        values = []
        for name in ("FIFO", "LRU"):
            trace = solve_study_problem(
                ReplacementProblem.model_validate(
                    {
                        "kind": "replacement",
                        "algorithm": name,
                        "frame_count": 3,
                        "references": [1, 2, 3, 1, 4],
                    }
                )
            )
            values.append(f"{name} 换出页 {trace['steps'][-1]['values']['evicted']}")
        data["calculation"] = "，".join(values) + "。"
    return data
