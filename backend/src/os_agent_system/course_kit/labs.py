"""Allowlisted instructional simulations. One input and frame contract for all subjects."""

# ruff: noqa: RUF001
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Frame = dict[str, Any]


def frame(items: list[Any], note: str, active: int = 0, extra: str = "") -> Frame:
    return dict(items=[str(x) for x in items], note=note, active=active, extra=extra)


def container(value: str, stack: bool = False) -> list[Frame]:
    seq = value.split()
    if not 1 <= len(seq) <= 20:
        raise ValueError("请输入 1 至 20 个操作")
    items: list[str] = []
    frames = []
    for op in seq:
        if op == "-" and items:
            x = items.pop(-1 if stack else 0)
            note = f"从{'栈顶' if stack else '队头'}取出 {x}"
        elif re.fullmatch(r"[\w]{1,5}", op):
            items.append(op)
            note = f"{op} 进入{'栈顶' if stack else '队尾'}"
        else:
            raise ValueError("只接受短名称或 -，空容器不能取出")
        frames.append(frame(items, note, len(items) - 1 if stack else 0, "下一项从高亮位置取出"))
    return frames


def graph(value: str, topo: bool = False) -> list[Frame]:
    edges = value.upper().split()
    if not 1 <= len(edges) <= 20 or any(not re.fullmatch("[A-Z]{2}", e) for e in edges):
        raise ValueError("用 AB 表示 A 指向 B，最多 20 条边")
    nodes = list(dict.fromkeys("".join(edges)))
    adj = {v: sorted({edge[1] for edge in edges if edge[0] == v}) for v in nodes}
    degree = {v: sum(v in lst for lst in adj.values()) for v in nodes}
    q = [v for v in nodes if not degree[v]] if topo else [nodes[0]]
    seen = set(q)
    order: list[str] = []
    frames = [frame(q, "所有零入度节点入队" if topo else f"标记起点 {nodes[0]} 并入队")]
    frames[0].update(edges=edges, visited=[])
    while q:
        v = q.pop(0)
        order.append(v)
        added = []
        for w in adj[v]:
            degree[w] -= 1
            if degree[w] == 0 if topo else w not in seen:
                seen.add(w)
                q.append(w)
                added.append(w)
        frames.append(
            frame(q, f"取出 {v}，新入队 {'、'.join(added) or '无'}", 0, "输出 " + " → ".join(order))
        )
        frames[-1].update(edges=edges, visited=order.copy())
    if topo and len(order) < len(nodes):
        frames.append(frame([v for v in nodes if degree[v]], "仍有顶点，图中存在有向环", -1))
    return frames


def numbers(value: str, lo: int, hi: int) -> list[int]:
    if not all(re.fullmatch("[0-9]{1,4}", s) for s in value.split()):
        raise ValueError("请输入空格分隔的非负整数")
    values = list(map(int, value.split()))
    if not lo <= len(values) <= hi:
        raise ValueError("请检查输入项数")
    return values


def binary(value: str) -> list[Frame]:
    target, *data = numbers(value, 2, 18)
    if sorted(data) != data:
        raise ValueError("数组必须升序排列")
    left, right = 0, len(data) - 1
    frames = []
    while left <= right:
        m = (left + right) // 2
        delta = data[m] - target
        note = "命中" if delta == 0 else ("排除左半和中点" if delta < 0 else "排除右半和中点")
        frames.append(
            frame(
                data,
                f"闭区间 [{left}, {right}]，中点下标 {m}，{note}",
                m,
                f"目标 {target}，中点值 {data[m]}",
            )
        )
        if delta == 0:
            return frames
        if delta < 0:
            left = m + 1
        else:
            right = m - 1
    return [*frames, frame(data, "区间为空，未找到目标", -1)]


def rr(value: str) -> list[Frame]:
    quantum, *jobs = numbers(value, 2, 9)
    if not min([quantum, *jobs]) or sum((x + quantum - 1) // quantum for x in jobs) > 60:
        raise ValueError("时间必须为正，轮次不得超过 60")
    queue = list(enumerate(jobs, 1))
    t = 0
    frames = []
    while queue:
        i, left = queue.pop(0)
        used = min(quantum, left)
        if used < left:
            queue.append((i, left - used))
        frames.append(
            frame(
                [f"P{j} · {x}" for j, x in queue],
                f"{t}–{t + used} 运行 P{i}，" + ("回到队尾" if used < left else "完成退出"),
                0,
                "队首在左，数字为剩余时长",
            )
        )
        t += used
    return frames


def stop_wait(value: str) -> list[Frame]:
    count, loss = numbers(value, 2, 2)
    if not 1 <= count <= 12 or loss > count:
        raise ValueError("发送 1 至 12 帧，丢失编号为 0 或有效帧号")
    frames = []
    for i in range(1, count + 1):
        bit = (i - 1) % 2
        frames.append(frame([f"发送 {bit}", "→", f"交付 {i}"], f"接收第 {i} 帧并交付一次", 2))
        if loss == i:
            frames.extend(
                [
                    frame(["等待", "×", f"ACK {bit}"], "确认丢失，发送端超时", 1),
                    frame([f"重发 {bit}", "→", "丢弃重复帧"], "接收端不重复交付，重发确认", 2),
                ]
            )
        frames.append(frame(["收到确认", "←", f"ACK {bit}"], f"下一帧使用序号 {1 - bit}", 0))
    return frames


def adder(value: str) -> list[Frame]:
    a, b = numbers(value, 2, 2)
    if max(a, b) > 255:
        raise ValueError("仅模拟 8 位无符号数")
    frames = [frame([f"R1={a}", f"R2={b}", "ALU", "R3"], "读取寄存器，选择加法", 0)]
    carry = out = 0
    for i in range(8):
        x, y = a >> i & 1, b >> i & 1
        s = x ^ y ^ carry
        c = (x & y) | (carry & (x ^ y))
        out |= s << i
        frames.append(
            frame(
                [f"A {x}", f"B {y}", f"进位 {carry}", f"和 {s}", f"送出 {c}"],
                f"第 {i} 位全加器，低位先算",
                3,
                f"部分和 {out:08b}",
            )
        )
        carry = c
    return [*frames, frame(["R1", "R2", "ALU", f"R3={out}"], f"低 8 位写回，进位标志 {carry}", 3)]


@dataclass(frozen=True)
class Lab:
    title: str
    hint: str
    sample: str
    run: Callable[[str], list[Frame]]


LABS = {
    "queue": Lab("队列", "从左往右操作，- 表示出队", "甲 乙 - 丙 -", container),
    "stack": Lab("栈", "从左往右操作，- 表示弹出", "1 2 - 3 -", lambda v: container(v, True)),
    "bfs": Lab(
        "广度优先搜索 BFS",
        "AB 表示 A 指向 B，首字母为起点，邻居按字母排序",
        "AB AC BD CD DE",
        graph,
    ),
    "topo": Lab(
        "拓扑排序", "AB 表示 A 指向 B，初始同级按输入顺序", "AC BC CD", lambda v: graph(v, True)
    ),
    "binary": Lab("二分查找", "第一项是目标，其余为升序数组", "8 2 4 6 8 10", binary),
    "rr": Lab("时间片轮转", "第一项为时间片，其余是同时到达的进程时长", "2 5 1 3", rr),
    "arq": Lab("停止等待协议", "帧数和丢失一次确认的帧号，0 表示无丢失", "3 2", stop_wait),
    "add8": Lab("全加器与寄存器数据通路", "输入两个 0 至 255 的整数", "173 94", adder),
}
