"""Closed, course-specific implications. Unknown is not false. No LLM-authored rules."""

# ruff: noqa: RUF001
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

from .course_agent_context import AgentContext, static_lessons
from .lesson_checks import catalog
from .tutor_reasoning import match


@dataclass(frozen=True)
class Constraint:
    code: str
    subjects: tuple[str, ...]
    # Only complete, unqualified assertions have polarity; interrogatives don't.
    allow: str
    deny: str
    check: str


RULES = (
    Constraint(
        "01-030",
        ("系统调用", "库函数"),
        "库函数不一定触发系统调用",
        "库函数一定触发系统调用",
        "是否实际请求了内核服务",
    ),
    Constraint(
        "02-041",
        ("阻塞", "就绪", "唤醒"),
        "唤醒不等于立即运行",
        "唤醒等于立即运行",
        "事件完成后是否已获得 CPU",
    ),
    Constraint(
        "03-050",
        ("银行家", "安全序列", "不安全"),
        "不安全不一定死锁",
        "不安全一定死锁",
        "最大需求与当前实际等待是否相同",
    ),
    Constraint(
        "04-038",
        ("快表", "TLB"),
        "快表未命中不一定缺页",
        "快表未命中一定缺页",
        "页表项是否有效、驻留且允许本次访问",
    ),
    Constraint(
        "05-009",
        ("FIFO", "LRU", "OPT算法"),
        "FIFO命中不改变装入顺序",
        "FIFO命中改变装入顺序",
        "淘汰按首次装入还是最近访问",
    ),
    Constraint(
        "06-016", ("DMA",), "DMA需要CPU初始化", "DMA不需要CPU初始化", "谁负责初始化，谁搬运数据"
    ),
    Constraint(
        "07-018",
        ("硬链接", "符号链接", "软链接"),
        "硬链接共享同一索引节点",
        "硬链接不共享同一索引节点",
        "同一文件系统内指向 inode 还是路径",
    ),
    Constraint(
        "08-032",
        ("SCAN", "扫描调度", "电梯算法"),
        "SCAN需要初始方向",
        "SCAN不需要初始方向",
        "当前磁道和移动方向",
    ),
)
# Conditions for one reference in the textbook demand-paging model. Each rule
# requires every antecedent; absence of an antecedent never licenses its inverse.
PAGING = (
    (("快表未命中",), "查页表"),
    (("查页表", "合法访问", "页面未驻留"), "发生缺页"),
    (("查页表", "合法访问", "页面已驻留"), "无须调页"),
    (("发生缺页", "有空闲页框"), "无须置换"),
    (("发生缺页", "无空闲页框", "允许置换"), "需要置换"),
    (("需要置换", "淘汰脏页", "采用写回"), "需保留脏页修改"),
)
IMPLICATIONS = {
    "01-030": (
        (("用户态", "调用库函数", "请求内核服务"), "经系统调用接口"),
        (("经系统调用接口",), "进入内核态处理"),
        (("进入内核态处理", "正常返回用户程序"), "恢复用户态执行"),
    ),
    "02-041": (
        (("进程阻塞", "等待事件完成", "已唤醒"), "进入就绪队列"),
        (("进入就绪队列", "获得CPU"), "开始运行"),
        (("进入就绪队列", "未获得CPU"), "仍需等待调度"),
    ),
    "03-050": (
        (("银行家算法", "没有安全序列"), "处于不安全状态"),
        (("处于不安全状态", "仅知道最大需求"), "无法据此判定已经死锁"),
        (("试分配", "处于不安全状态"), "撤销试分配"),
        (("银行家算法", "存在安全序列"), "处于安全状态"),
    ),
    "04-038": PAGING,
    "05-009": (
        (("LRU", "访问命中"), "更新最近访问顺序"),
        (("更新最近访问顺序", "至少两个页框", "下一步立即置换"), "本次命中页不是最久未用页"),
        (("FIFO", "访问命中"), "装入顺序不变"),
        (("装入顺序不变", "命中页最早装入", "下一步立即置换"), "换出本次命中页"),
    ),
    "06-016": (
        (("DMA", "CPU已初始化", "设备就绪", "总线已授权"), "控制器可搬运数据"),
        (("控制器可搬运数据", "块传输完成", "启用完成中断"), "通知CPU处理完成事件"),
    ),
    "07-018": (
        (("两个硬链接", "原链接数为2", "删除其中一个名字"), "链接数变为1"),
        (("链接数变为1",), "不能因这次删除回收文件数据"),
        (("符号链接", "目标路径已不存在"), "链接悬空"),
        (("链接悬空", "同路径新建文件"), "重新解析可指向新文件"),
    ),
    "08-032": (
        (("SCAN", "向大号移动", "两侧都有请求", "当前磁道没有请求"), "先服务大号一侧"),
        (("先服务大号一侧", "请求集固定"), "在更大磁道中选最近请求"),
        (("SCAN", "方向未知", "两侧都有请求", "当前磁道没有请求"), "不足以确定第一站"),
    ),
}
EXCLUSIVE = (
    ("获得CPU", "未获得CPU"),
    ("没有安全序列", "存在安全序列"),
    ("向大号移动", "向小号移动"),
    ("向大号移动", "方向未知"),
    ("用户态", "内核态"),
    ("FIFO", "LRU"),
    ("页面已驻留", "页面未驻留"),
    ("有空闲页框", "无空闲页框"),
    ("发生缺页", "无须调页"),
    ("无须置换", "需要置换"),
)


def derive(facts: set[str], code: str = "04-038") -> list[str]:
    known = set(facts)
    proof = []
    while True:
        if any(a in known and b in known for a, b in EXCLUSIVE):
            return ["条件冲突，请先确认是否指同一次访问。"]
        for premises, result in IMPLICATIONS[code]:
            if result not in known and known.issuperset(premises):
                proof.append("、".join(premises) + " → " + result)
                known.add(result)
                break
        else:
            return proof


def normalize(query: str) -> str:
    # "Device ready" is not the process state. Retain other mentions of readiness.
    return re.sub(r"(设备|控制器|端口|数据)(已经|已)?就绪", r"\1可用", query.upper())


def targets(part: str) -> set[str]:
    part = normalize(part)
    codes = {rule.anchor for rule in match(part)}
    codes.update(r.code for r in RULES if any(s in part.upper() for s in r.subjects))
    if not codes:
        codes.update(k for k, v in catalog()["rules"].items() if v["concept"] in part)
    return codes


def key_for(url: str) -> str | None:
    path = unquote(urlsplit(url).path)
    direct = catalog()["anchors"].get(path.split("/")[-1])
    if direct:
        return str(direct)
    if path.startswith("/learn/final/"):
        for lesson in static_lessons():
            if lesson["url"] == path:
                value = catalog()["anchors"].get(lesson["key"])
                return str(value) if value else None
    return None


def assertions(text: str) -> set[str]:
    # Closed phrases only. Do not assign polarity to quoted misconceptions or questions.
    out = set()
    for sentence in re.split("[。！；\\n]", text):
        phrase = re.sub(r"\s+", "", sentence).upper().replace("TLB", "快表")
        phrase = phrase.replace("快表没有命中", "快表未命中").replace("快表未命中就", "快表未命中")
        phrase = phrase.replace("必然发生缺页", "一定缺页").replace("一定发生缺页", "一定缺页")
        phrase = phrase.replace("不安全状态", "不安全").replace("一定发生死锁", "一定死锁")
        out.add(phrase)
    return out


def inspect(query: str, context: AgentContext) -> list[dict[str, Any]]:
    # A trailing presentation request is not an alternative case.
    question = re.sub(
        r"(?<=[。？?])\s*(?:请|麻烦)?(?:分别|逐步|分步|逐条|详细|简要)?(?:解释|说明|分析|回答|推演)(?:一下)?[。！!]*\s*$",
        "",
        query.strip(),
    )
    entries = [e for e in context.evidence if e.id not in context.heading_evidence_ids]
    result = []
    for rule in RULES:
        if not any(word in normalize(query) for word in rule.subjects):
            continue
        candidates = [
            e
            for e in entries
            if key_for(e.url) == rule.code and any(word in e.text.upper() for word in rule.subjects)
        ]
        disagree = [e.id for e in candidates if rule.deny in assertions(e.text)]
        support = [e.id for e in candidates if rule.allow in assertions(e.text)]
        status = (
            "conflict"
            if disagree
            else "supported"
            if support
            else "partial"
            if candidates
            else "missing"
        )
        item: dict[str, Any] = {
            "status": status,
            "check": rule.check,
            "candidates": [e.id for e in candidates[:3]],
            "contradictions": disagree[:3],
        }
        if candidates and not disagree:
            clauses = {
                re.sub(r"\s+", "", c).upper() for c in re.split(r"[，,、。；;：:？?]", question)
            }
            clauses.discard("")
            # Don't combine cases separated by conditionals, alternatives or questions.
            if not re.search("如果|假如|还是|或者|若|反之|分别|两次|不同|另一个|[？?].+", question):
                allowed = {f for p, _ in IMPLICATIONS[rule.code] for f in p}
                allowed.update(f for pair in EXCLUSIVE for f in pair)
                proof = derive(clauses.intersection(allowed), rule.code)
                if proof:
                    item["conditional_steps"] = proof
                    if "条件冲突" in proof[0]:
                        item["status"] = "inconsistent"
        result.append(item)
    return result[:3]


def contradicts(text: str) -> bool:
    sentences = assertions(text)
    return any(r.deny in sentences for r in RULES)
