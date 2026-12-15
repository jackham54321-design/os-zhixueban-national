"""OS course adapter. Counterexamples never include the delayed assessment."""

# ruff: noqa: RUF001
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

from os_agent_system.course_kit import Lens, Probe

from .lesson_checks import catalog
from .study_tools import PageEntry, PagingProblem, ReplacementProblem, solve_study_problem


@lru_cache(maxsize=1)
def lenses() -> dict[str, Lens]:
    rows = {}
    for line in (Path(__file__).parent / "data/tutor_lenses.tsv").read_text("utf8").splitlines():
        code, terms, left, right, task, answer, other, reason = line.split("\t")
        if code in rows:
            raise ValueError(code)
        rows[code] = Lens(tuple(terms.split(",")), left, right, Probe(task, answer, other, reason))
    if rows.keys() != catalog()["rules"].keys():
        raise ValueError("课程规则和对照卡缺少一一对应关系")
    return rows


def stretch(code: str, salt: str) -> Probe:
    """Stable replay within a session. Never use global randomness for grading."""
    base = lenses()[code].stretch
    n = 2 + int.from_bytes(hashlib.sha256(f"{code}/{salt}".encode()).digest()[:2], "big") % 7

    def numeric(question: str, answer: int, other: int, *steps: str) -> Probe:
        return Probe(question, str(answer), str(other), steps[-1], steps[:-1])

    if code == "02-023":
        size = 2 * n + 3
        return numeric(
            f"容量 {size}，已有 {n + 2} 件，先取 2 件再放 1 件。还能连续放几件",
            size - (n + 1),
            size - (n + 2),
            f"取走后有 {n + 2} − 2 = {n} 件。",
            f"放回一件后有 {n + 1} 件。",
            f"可放数量 = {size} − {n + 1} = {n + 2}。",
        )
    if code == "03-003":
        return numeric(
            f"时刻 1 到达，4 首次运行，{n + 10} 完成，共占 CPU 4，阻塞 2。就绪等待多久",
            n + 3,
            n + 5,
            f"周转时间为 {n + 10} − 1 = {n + 9}。",
            f"扣除运行和阻塞时间，就绪等待为 {n + 9} − 4 − 2 = {n + 3}。",
        )
    if code == "04-032":
        return numeric(
            f"基址 {n * 100}，长度 80 字节，偏移从 0 起。最大合法物理地址是多少",
            n * 100 + 79,
            n * 100 + 80,
            "80 个字节的偏移范围为 0 到 79。",
            f"最后一个合法地址是 {n * 100} + 79 = {n * 100 + 79}。",
        )
    if code == "04-008":
        size = n * 8 + (n % 3 + 1)
        return numeric(
            f"按 8 KiB 整页分配，申请 {size} KiB，末页内部碎片有多少 KiB",
            8 - size % 8,
            size % 8,
            f"前 {n} 页用满，末页使用了 {size % 8} KiB。",
            f"计算未使用部分，8 − {size % 8} = {8 - size % 8} KiB。",
        )
    if code == "04-021":
        address = n * 256 + n + 1
        problem = PagingProblem(
            kind="paging",
            page_unit="B",
            address=address,
            page_size=256,
            page_table=[PageEntry(page=n, frame=n + 2)],
        )
        run = solve_study_problem(problem)
        return Probe(
            f"页长 256 字节，地址 {address}，页 {n} 映到框 {n + 2}。物理地址是多少",
            str(run["facts"]["physical_address"]),
            str(address),
            "余数不变，只替换页号。",
            tuple(s["detail"] for s in run["steps"]),
        )
    if code == "05-009":
        refs = [n, n + 1, n + 2, n if n % 2 else n + 2, n + 3]
        results = {}
        for name in ("FIFO", "LRU"):
            run = solve_study_problem(
                ReplacementProblem.model_validate(
                    {"kind": "replacement", "algorithm": name, "frame_count": 3, "references": refs}
                )
            )
            results[name] = run["steps"][-1]["values"]["evicted"]
        same = results["FIFO"] == results["LRU"]
        return Probe(
            f"3 个空框访问 {'、'.join(map(str, refs))}。最后 FIFO 和 LRU 换出的页相同吗",
            "相同" if same else "不同",
            "不同" if same else "相同",
            "命中只更新最近使用顺序。比较两种顺序中排在最前的页。",
            tuple(f"{name} 换出页 {value}" for name, value in results.items()),
        )
    if code == "05-015":
        refs = [n + 2, n, n + 1, n, n + 1, n + 2 if n % 2 else n]
        pages = sorted(set(refs[-4:]))
        return numeric(
            f"访问 {'、'.join(map(str, refs))}，只看最后 4 次。工作集大小是多少页",
            len(pages),
            4,
            f"截取窗口 {refs[-4:]}。",
            f"只数不同的页 {pages}，共 {len(pages)} 页。",
        )
    if code == "06-025":
        return numeric(
            f"双缓冲，输入每块 {n} ms，处理每块 {n + 2} ms，切换免费。稳态每隔多少 ms 完成一块",
            max(n, n + 2),
            n + n + 2,
            f"首块需要 {n} + {n + 2} = {2 * n + 2} ms。",
            f"后续输入和处理可以重叠，瓶颈是每块 {n + 2} ms 的处理。",
        )
    if code == "07-006":
        return numeric(
            f"记录长 80 字节，无文件头，从 0 编号。编号 {n} 的字节偏移是多少",
            n * 80,
            (n - 1) * 80,
            f"前面有编号 0 到 {n - 1} 的 {n} 条记录。",
            f"应跳过 {n} × 80 = {n * 80} 字节。",
        )
    if code == "07-028":
        size = 2 ** (n + 5)
        count = size // 4
        return numeric(
            f"索引块 {size} 字节，地址 4 字节。一个二级间接索引根最多覆盖多少数据块",
            count**2,
            count,
            f"每个索引块放 {size} ÷ 4 = {count} 个地址。",
            f"每个下级块又能指向 {count} 块，共 {count} × {count} = {count**2} 块。",
        )
    if code == "08-032":
        start = 40 + n
        return numeric(
            f"磁道 0 到 99，磁头 {start} 向上，只有 70 和 20。严格 SCAN 服务完两者共走多少",
            99 - start + 79,
            70 - start + 50,
            f"经过 70，继续到 99，共走 {99 - start}。",
            f"转向后走到 20，总距离为 {99 - start} + 79 = {99 - start + 79}。",
        )
    if code == "08-034":
        blocks = n * 8 + n - 1
        return numeric(
            f"磁盘有 {blocks} 块，每块占 1 位，按整字节存位图至少需要几字节",
            (blocks + 7) // 8,
            blocks // 8,
            f"{blocks} ÷ 8 得 {n} 余 {n - 1}。",
            f"余下的位仍要占一个字节，合计 {n + 1} 字节。",
        )
    if code == "timeline":
        return numeric(
            f"设备任务要 {n} ms，CPU 任务要 {10 - n} ms，独立且同时开始，多久都完成（ms）",
            max(n, 10 - n),
            10,
            "两个任务共用时间轴，不必串行。",
            f"取较长的一段，max({n}, {10 - n}) = {max(n, 10 - n)}。",
        )
    return base
