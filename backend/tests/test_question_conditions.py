# Full-width digits and punctuation are intentional input cases.
# ruff: noqa: RUF001
import json

import pytest

from os_agent_system.modules.qa import intent
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentPage
from os_agent_system.modules.qa.question_conditions import conflict, missing


@pytest.mark.parametrize(
    ("message", "part"),
    [
        ("三个格子开始全空，访问1，2，5，1，3，缺页几次？", "算法"),
        ("LRU 访问1、3、7、8，一共缺页多少次？", "页框"),
        ("按 FIFO 分了三个物理页框，依次访问９，１，２，７，缺页几次？", "全空"),
        ("A、B 需要3和6毫秒，按 RR 轮转调度，画甘特图", "时间片"),
        ("逻辑地址1289，物理地址是多少？", "每页"),
        ("每页512B，虚拟地址为1041，求物理地址。", "页框号"),
        ("读写头停在81，等着的是9、113，电梯法先读哪个？", "方向"),
    ],
)
def test_missing_premises(message, part):
    assert part in missing(message)
    assert intent.needs_clarification(AgentAsk(page=AgentPage(course_id="c"), message=message))
    raw = '{"topics":[],"need":"missing","ask":""}'
    body = json.loads(intent.clarification(raw, {}, message))
    assert part in body["paragraphs"][0]["text"]
    assert not body["suggestions"]


@pytest.mark.parametrize(
    "message",
    [
        "三个空页框，按 FIFO 从空开始，访问1、2、3、4，缺页几次？",
        "已分配 3 个页框，初始为空，LRU 访问 1、2、3、1、4，换出谁？",
        "给三个和四个页框，分别比较缺页次数，为什么可能更多？",
        "一页 1KB，图上却写每页1024字节，这是同一个大小吗？",
        "三个页框，老师更正为两个页框，以两个为准。LRU 初始为空，访问1、2、3，换出谁？",
        "磁头在30，另有12和40，之前在25，SCAN先去哪里？",
        "时间片轮转调度，时间片为2毫秒，A、B各要4、6毫秒，画甘特图",
        "页号2对应页框10，页长1KB，逻辑地址2049，物理地址是多少？",
    ],
)
def test_do_not_invent_gap(message):
    assert not missing(message) and not conflict(message)
    assert not intent.needs_clarification(AgentAsk(page=AgentPage(course_id="c"), message=message))


@pytest.mark.parametrize(
    ("message", "a", "b"),
    [
        ("题干说三个页框，后面却写只有两格，怎么算缺页？", "2", "3"),
        ("题干给出十二个页框，图中又说只有十五个页框", "12", "15"),
        ("每页2KB，表里却标成了每页4096字节。", "2048", "4096"),
    ],
)
def test_contradiction_precedes_missing(message, a, b):
    body = json.loads(intent.clarification("{}", {}, message))
    question = body["paragraphs"][0]["text"]
    assert a in question and b in question and question.count("？") == 1


def test_colloquial_contrast_is_scoped():
    question = "大家抢资源，但一个任务一直轮不到，是跟别人互相等住了吗？"
    concepts = {"a": "同步与互斥", "b": "死锁与饥饿"}
    assert "饥饿" in intent.contrast_question(question, concepts)
    assert not intent.contrast_question(question, {"a": "同步与互斥"})
    assert not intent.contrast_question("文件、进程、读盘", concepts)


@pytest.mark.parametrize("text", ["两个页框。", "时间片=3ms", "向上", "按LRU", "初始为空"])
def test_short_confirmation(text):
    assert intent.parameter_reply(text)
