"""Conservative, local premise checks for the question reader, never an answer key."""

# ruff: noqa: RUF001

from __future__ import annotations

import re
import unicodedata

_DIGITS = "零一二三四五六七八九"
_COUNT = r"(?:[0-9]{1,7}|[一二三四五六七八九]?十[一二三四五六七八九]?|[一二三四五六七八九两])"
_FRAMES = re.compile(
    rf"(?<![0-9一二三四五六七八九十百])({_COUNT})(?:个|块|只)?(?:空的?|物理)?(?:页框|物理块|格子|格(?!式)|槽位)"
    rf"|(?:页框数|物理块数|页框总数|框数|格子)(?:总共|一共|只有|有|是|为|=|:)*({_COUNT})(?![0-9])"
)
_SIZE = re.compile(
    rf"(?:页大小|每页|一页|页面大小|页长)(?:大小|为|是|有|:|=)*({_COUNT})(kib|kb|k|字节|b)", re.I
)


def compact(query: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", query)).strip("，。！？!?,")


def _number(token: str) -> int:
    if token.isascii():
        return int(token)
    if "十" in token:
        left, right = token.split("十")
        return _DIGITS.index(left or "一") * 10 + _DIGITS.index(right or "零")
    if token == "两":
        return 2
    return _DIGITS.index(token)


def _frames(text: str) -> set[int]:
    return {_number(a or b) for a, b in _FRAMES.findall(text)}


# Require two independent clues, and only project concepts the course actually
# offers. These are disambiguation questions, not assertions about the learner.
_CONTRASTS = (
    (
        "快表与缺页",
        r"地址翻译|地址转换|页表|页号",
        r"小本|小表|缓存|快表|TLB|没查到",
        "你想问的是快表没命中后要查页表，还是查到页面不在内存后要读盘？",
    ),
    (
        "死锁与饥饿",
        r"等待|等着|等住|卡住|卡死|拿不到|抢不到|轮不到",
        r"资源|锁|互相|一直|进程",
        "要分清死锁和饥饿，先看其他进程还能不能继续推进。你说的是互相等住，还是只有一个进程总轮不到？",
    ),
    (
        "硬链接与符号链接",
        r"文件|目录|名字",
        r"同一份|删|路径|指向|快捷方式",
        "你说的另一个名字，是和原文件指向同一个索引节点的硬链接，还是保存路径的符号链接？",
    ),
    (
        "同步与互斥",
        r"进程|线程|任务",
        r"先后|顺序|轮流|共用|同时进|先做完",
        "你想分清同步和互斥吗？这里要求按先后顺序执行，还是一次只允许一个任务进入？",
    ),
)


def contrast_question(query: str, topics: dict[str, str]) -> str:
    found = [
        ask
        for concept, first, second, ask in _CONTRASTS
        if concept in topics.values()
        and re.search(first, query, re.I)
        and re.search(second, query, re.I)
    ]
    return found[0] if len(found) == 1 else ""


def conflict(query: str) -> str:
    text = compact(query)
    if len(text) > 600 or re.search(
        r"分别|对比|比较|两种情况|如果|假如|改成|增加到|减少到|更正|说错|笔误|以.{1,8}为准|从.{1,6}变|不再|不是",
        text,
    ):
        return ""
    if not re.search(
        r"却|又(?:说|写|给|标)|一会|同一|对不上|矛盾|不一致|到底|题干.{1,48}(?:图|表|后面)", text
    ):
        return ""
    counts = sorted(_frames(text))
    if len(counts) == 2 and re.search(r"页框|物理块|缺页|置换|访问|淘汰|FIFO|LRU|OPT", text, re.I):
        return f"同一次推演里，能用的页框到底是 {counts[0]} 个还是 {counts[1]} 个？"
    sizes = {
        _number(n) * (1024 if unit.lower().startswith("k") else 1)
        for n, unit in _SIZE.findall(text)
    }
    if len(sizes) == 2:
        lo, hi = sorted(sizes)
        return f"换成字节后出现了两个页大小，本题每页是 {lo} B 还是 {hi} B？"
    return ""


def missing(query: str) -> str:
    text = compact(query)
    if len(text) > 600:
        return ""
    # Seeking order needs the initial direction only if it can change the answer.
    if (
        re.search(r"电梯(?:算法|法|调度|那种)?|(?<![a-z-])(?:scan|look)(?![a-z])", text, re.I)
        and re.search(
            r"下一(?:站|个|次|步)|先(?:去|到|访问|服务|跑|找|读|取|处理|扫)|第一(?:站|个)|先谁",
            text,
        )
        and not re.search(
            r"[向往朝][大小高低左右上下内外]|递增|递减|上行|下行|增大|减小|外圈|内圈|从\d+(?:到|移|过来)|刚从|之前在|上一(?:站|个)|比较|分别",
            text,
        )
    ):
        head = re.search(
            r"(?:磁头|读写头)(?:当前|现在|起始|初始|位置|位于|停在|卡在|在|是|为|:|=)*([0-9]+)",
            text,
        )
        if head:
            position = int(head[1])
            queue = [
                int(n)
                for n in re.findall(r"[0-9]+", text[: head.start()] + "," + text[head.end() :])
            ]
            if queue and min(queue) < position < max(queue) and position not in queue:
                return "磁头起初朝磁道号增大还是减小的方向移动？"
    if (
        re.search(r"页号|逻辑地址|虚拟地址|页内偏移", text)
        and re.search(r"\d", text)
        and re.search(
            r"物理地址(?:是|为|等于|到底是)?(?:多少|几)|求(?:出)?物理地址|实际(?:落|放)在(?:哪|几)",
            text,
        )
        and not re.search(r"页表|页框|块号|帧号|映射|物理块|基址|装入|驻留|对应|缺页|越界", text)
    ):
        if "页内偏移" not in text and not re.search(
            r"页大小|每页|页长|页面大小|一页|页内地址.{0,3}位", text
        ):
            return "要先把逻辑地址拆成页号和偏移，题目给出的每页大小是多少？"
        return "页表中，这个逻辑页对应的物理页框号是多少？"
    sequence = re.search(r"\d+(?:[,、→\-]\d+){2,}", text)
    if (
        sequence
        and re.search(r"缺页|踢|淘汰|换出|扔掉|置换", text)
        and re.search(r"多少|几次|谁|哪|求|算算|缺几", text)
        and not re.search(r"分别|对比|比较|为什么|为何|怎么理解|工作集|不考虑|理论上", text)
    ):
        if not _frames(text) and not re.search(
            r"(?:分配|容量|内存能放|可装|能装).{0,4}" + _COUNT, text
        ):
            return "这道页面置换题一共分配了几个页框？"
        if not re.search(
            r"FIFO|LRU|OPT|CLOCK|LFU|先进先出|最先来|最早进|最近.{0,6}(?:用|碰|访问)|最佳|最优|时钟|第二次机会",
            text,
            re.I,
        ):
            return "题目指定了哪种页面置换算法，例如 FIFO、LRU 或 OPT？"
        if not re.search(
            r"初始|开始|为空|空的|空页框|空框|空着|全空|原来|已装|已有|预装|从空", text
        ):
            return "第一次访问前，页框是全空的，还是已经装有页面？"
    if (
        re.search(r"时间片轮转|轮转调度|(?<![a-z])rr(?![a-z])", text, re.I)
        and re.search(r"完成时间|周转时间|甘特图|执行顺序|执行次序|等待时间|调度顺序", text)
        and len(re.findall(r"\d+", text)) >= 2
        and not re.search(r"为什么|概念|公式|怎么理解", text)
        and not re.search(
            r"(?:时间片(?:大小|长度)?|每次(?:最多)?(?:执行|运行)|量子|q)(?:是|为|=|:|取|给)?"
            + _COUNT,
            text,
            re.I,
        )
    ):
        return "轮转时每个进程一次最多运行多久，也就是时间片有多长？"
    return ""
