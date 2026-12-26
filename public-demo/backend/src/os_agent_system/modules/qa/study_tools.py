"""Small, deterministic course tools. No I/O, executable input, grading or model calls."""
# Chinese punctuation and mathematical symbols are intentional in teaching text.
# ruff: noqa: RUF001

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TOOL_VERSION = "os-study-tools-1"
Count = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PageEntry(ToolInput):
    page: Count
    frame: Count | None = None
    present: bool = True

    @model_validator(mode="after")
    def check_absent_frame(self) -> "PageEntry":
        if not self.present and self.frame is not None:
            raise ValueError("absent_page_cannot_have_a_frame")
        return self


class PagingProblem(ToolInput):
    kind: Literal["paging"]
    address: Annotated[int, Field(strict=True, ge=0, le=281_474_976_710_655)]
    page_size: Annotated[int, Field(strict=True, ge=1, le=1_048_576)] | None = None
    page_unit: Literal["B", "KB"] = "KB"
    memory_size: Annotated[int, Field(strict=True, ge=1, le=1_000_000_000)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    memory_unit: Literal["B", "KB"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    frame_count: Annotated[int, Field(strict=True, ge=1, le=1_000_000)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    page_count: Annotated[int, Field(strict=True, ge=1, le=1_000_000)] | None = None
    page_table: list[PageEntry] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def check_table(self) -> PagingProblem:
        has_memory = any(
            value is not None for value in (self.memory_size, self.memory_unit, self.frame_count)
        )
        if has_memory:
            if self.memory_size is None or self.memory_unit is None or self.frame_count is None:
                raise ValueError("incomplete_memory_conditions")
            total = self.memory_size * (1024 if self.memory_unit == "KB" else 1)
            if total < self.frame_count or total % self.frame_count:
                raise ValueError("memory_not_divisible_into_equal_byte_frames")
            if total // self.frame_count > 1_048_576 * 1024:
                raise ValueError("page_size_exceeds_tool_limit")
            if self.page_size is not None and total // self.frame_count != self.page_size * (
                1024 if self.page_unit == "KB" else 1
            ):
                raise ValueError("page_size_conflicts_with_memory_conditions")
            if any(
                entry.frame is not None and entry.frame >= self.frame_count
                for entry in self.page_table
            ):
                raise ValueError("physical_frame_out_of_range")
        elif self.page_size is None:
            raise ValueError("missing_page_size_or_memory_conditions")
        pages = [entry.page for entry in self.page_table]
        if len(pages) != len(set(pages)):
            raise ValueError("duplicate_page")
        if self.page_count is not None and any(page >= self.page_count for page in pages):
            raise ValueError("page_table_out_of_range")
        return self


class BankerProcess(ToolInput):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,11}$")
    allocation: list[Count] = Field(min_length=1, max_length=4)
    maximum: list[Count] = Field(min_length=1, max_length=4)


class BankerRequest(ToolInput):
    process: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,11}$")
    resources: list[Count] = Field(min_length=1, max_length=4)


class BankerProblem(ToolInput):
    kind: Literal["banker"]
    available: list[Count] = Field(min_length=1, max_length=4)
    processes: list[BankerProcess] = Field(min_length=1, max_length=8)
    request: BankerRequest | None = None

    @model_validator(mode="after")
    def check_dimensions(self) -> BankerProblem:
        dimension = len(self.available)
        names = [process.name for process in self.processes]
        if len(names) != len(set(names)):
            raise ValueError("duplicate_process")
        for process in self.processes:
            if len(process.allocation) != dimension or len(process.maximum) != dimension:
                raise ValueError("resource_dimensions")
            if any(a > m for a, m in zip(process.allocation, process.maximum, strict=True)):
                raise ValueError("allocation_exceeds_maximum")
        if self.request and (
            self.request.process not in names or len(self.request.resources) != dimension
        ):
            raise ValueError("request_dimensions_or_process")
        return self


class ReplacementProblem(ToolInput):
    kind: Literal["replacement"]
    algorithm: Literal["FIFO", "LRU", "OPT"]
    frame_count: Annotated[int, Field(strict=True, ge=1, le=8)]
    references: list[Count] = Field(min_length=1, max_length=64)


StudyProblem = Annotated[
    PagingProblem | BankerProblem | ReplacementProblem, Field(discriminator="kind")
]


def _vector(values: list[int]) -> str:
    return "(" + ", ".join(str(value) for value in values) + ")"


def _paging(problem: PagingProblem) -> dict[str, Any]:
    if problem.memory_size is not None and problem.frame_count is not None:
        total = problem.memory_size * (1024 if problem.memory_unit == "KB" else 1)
        size = total // problem.frame_count
        unit_step = {
            "title": "算出每页大小",
            "detail": (
                f"{problem.memory_size} KB ÷ {problem.frame_count} = "
                f"{problem.memory_size // problem.frame_count} KB = {size} B。每页和每框同样大。"
            ) if (
                problem.memory_unit == "KB" and problem.memory_size % problem.frame_count == 0
            ) else (
                f"物理内存 {problem.memory_size} {problem.memory_unit} = {total} B；"
                f"{total} ÷ {problem.frame_count} 个等大页框 = {size} B。每页和每框同样大。"
            ),
        }
    else:
        assert problem.page_size is not None
        size = problem.page_size * (1024 if problem.page_unit == "KB" else 1)
        unit_step = {
            "title": "统一单位",
            "detail": f"页大小 {problem.page_size} {problem.page_unit} = {size} B。",
        }
    page, offset = divmod(problem.address, size)
    steps: list[dict[str, Any]] = [unit_step]
    facts: dict[str, Any] = {"page_size_bytes": size, "page": page, "offset": offset}
    if problem.page_count is not None:
        facts["logical_capacity_bytes"] = problem.page_count * size
        steps.append(
            {
                "title": "按整页计算逻辑空间容量",
                "detail": (
                    f"按 {problem.page_count} 个逻辑页计算，每页 {size} B，"
                    f"整页容量为 {problem.page_count * size} B，"
                    f"对应整页地址范围为 0～{problem.page_count * size - 1} B。"
                    "末页可能没有用满。"
                ),
            }
        )
    starts = [
        {"page": entry.page, "frame": entry.frame, "address": entry.frame * size}
        for entry in sorted(problem.page_table, key=lambda row: row.page)
        if entry.present and entry.frame is not None
    ]
    if problem.page_count is not None and len(starts) == problem.page_count:
        facts["page_starts"] = starts
        steps.append(
            {
                "title": "按逻辑页号列出物理起点",
                "detail": f"每页的物理起点 = 对应页框号 × {size} B。按逻辑页号依次列出。",
                "values": {"page_starts": starts},
            }
        )
    steps.append(
        {
            "title": "分出页号和偏移",
            "detail": (
                f"{problem.address} ÷ {size} = {page} 余 {offset}。"
                f"商 {page} 是页号，余数 {offset} 是页内偏移。"
            ),
            "values": {"page": page, "offset": offset},
        }
    )
    assumptions = [
        "按字节编址；本工具沿用学校题设中 1 KB = 1024 B 的约定。",
        "只替换页号，页内偏移保持不变。",
    ]
    if problem.page_count is not None:
        assumptions.append(
            "仅按题目给出的逻辑页数计算整页容量；若未说明末页占满，"
            "不能认定进程实际使用了全部字节，也不能直接认定所有地址均有效。"
        )
    if problem.page_count is not None and page >= problem.page_count:
        steps.append(
            {
                "title": "检查页号范围",
                "detail": f"合法页号为 0～{problem.page_count - 1}，页号 {page} 越界，停止换算。",
            }
        )
        return {
            "status": "computed",
            "outcome": "address_out_of_range",
            "summary": "页号越界，不能继续换算。",
            "facts": facts,
            "steps": steps,
            "assumptions": assumptions,
        }
    entry = next((item for item in problem.page_table if item.page == page), None)
    if entry is None:
        steps.append(
            {
                "title": "补齐页表",
                "detail": (
                    f"给出的页表没有页 {page}。请补充这一项；缺少信息不能直接判断越界或缺页。"
                ),
            }
        )
        return {
            "status": "needs_input",
            "outcome": "missing_page_entry",
            "summary": f"还需要页 {page} 的页表项。",
            "facts": facts,
            "steps": steps,
            "assumptions": assumptions,
        }
    if not entry.present:
        steps.append(
            {
                "title": "查看页表",
                "detail": (
                    f"页 {page} 当前不在内存，发生缺页。题目未给调页后的页框，暂不能算物理地址。"
                ),
            }
        )
        return {
            "status": "computed",
            "outcome": "page_fault",
            "summary": "发生缺页，等待调页后再换算。",
            "facts": facts,
            "steps": steps,
            "assumptions": assumptions,
        }
    if entry.frame is None:
        return {
            "status": "needs_input",
            "outcome": "missing_frame",
            "summary": f"还需要页 {page} 对应的页框号。",
            "facts": facts,
            "steps": steps,
            "assumptions": assumptions,
        }
    physical = entry.frame * size + offset
    facts.update(frame=entry.frame, physical_address=physical)
    steps.extend(
        [
            {
                "title": "页号换成页框号",
                "detail": f"查页表：页 {page} → 页框 {entry.frame}。偏移仍是 {offset} B。",
                "values": {"page": page, "frame": entry.frame, "offset": offset},
            },
            {
                "title": "合成物理地址",
                "detail": f"{entry.frame} × {size} + {offset} = {physical} B。",
            },
        ]
    )
    return {
        "status": "computed",
        "outcome": "translated",
        "summary": f"物理地址为 {physical} B。",
        "facts": facts,
        "steps": steps,
        "assumptions": assumptions,
    }


def _banker(problem: BankerProblem) -> dict[str, Any]:
    # Work on copies: a safety check never changes the submitted allocation.
    work = list(problem.available)
    allocations = [list(process.allocation) for process in problem.processes]
    needs = [
        [
            maximum - allocated
            for maximum, allocated in zip(process.maximum, process.allocation, strict=True)
        ]
        for process in problem.processes
    ]
    steps: list[dict[str, Any]] = [
        {
            "title": "算出还需要多少资源",
            "detail": "Need = Max − Allocation，逐项相减。",
            "rows": [
                {"process": process.name, "need": need}
                for process, need in zip(problem.processes, needs, strict=True)
            ],
        },
    ]
    assumptions = [
        "所有资源向量按同一列顺序比较，每一项都不大于 Work 才能完成。",
        "这里只模拟完成与归还资源；不实际分配资源，也不判课程成绩。",
        "找不到安全序列表示不安全，不能据此断言此刻已经死锁。",
    ]
    facts: dict[str, Any] = {
        "need": {process.name: need for process, need in zip(problem.processes, needs, strict=True)}
    }
    if problem.request is not None:
        index = next(
            i
            for i, process in enumerate(problem.processes)
            if process.name == problem.request.process
        )
        requested = problem.request.resources
        if any(r > n for r, n in zip(requested, needs[index], strict=True)):
            return {
                "status": "computed",
                "outcome": "request_exceeds_need",
                "summary": "申请超过该进程声明的最大需求，不能受理。",
                "facts": facts,
                "steps": steps,
                "assumptions": assumptions,
            }
        if any(r > a for r, a in zip(requested, work, strict=True)):
            return {
                "status": "computed",
                "outcome": "request_wait",
                "summary": "可用资源不足，这次申请需等待。",
                "facts": facts,
                "steps": steps,
                "assumptions": assumptions,
            }
        work = [a - r for a, r in zip(work, requested, strict=True)]
        allocations[index] = [a + r for a, r in zip(allocations[index], requested, strict=True)]
        needs[index] = [n - r for n, r in zip(needs[index], requested, strict=True)]
        steps.append(
            {
                "title": "仅在副本中试分配",
                "detail": (
                    f"先给 {problem.request.process} {_vector(requested)}，"
                    f"Work 变成 {_vector(work)}，再检查是否安全。"
                ),
            }
        )
    sequence: list[str] = []
    pending = list(range(len(problem.processes)))
    while pending:
        eligible = next(
            (i for i in pending if all(n <= w for n, w in zip(needs[i], work, strict=True))), None
        )
        if eligible is None:
            steps.append(
                {
                    "title": "目前无法继续",
                    "detail": f"Work = {_vector(work)}；剩余进程的 Need 都有分量超过 Work。",
                    "rows": [
                        {"process": problem.processes[i].name, "need": needs[i]} for i in pending
                    ],
                }
            )
            facts.update(
                sequence=sequence,
                remaining=[problem.processes[i].name for i in pending],
                final_work=work,
            )
            return {
                "status": "computed",
                "outcome": "request_unsafe" if problem.request else "unsafe",
                "summary": "试分配后不安全，这次申请应等待，原分配不变。"
                if problem.request
                else "该状态不安全：不能找到所有进程都能完成的顺序。",
                "facts": facts,
                "steps": steps,
                "assumptions": assumptions,
            }
        before = list(work)
        process = problem.processes[eligible]
        work = [w + a for w, a in zip(work, allocations[eligible], strict=True)]
        sequence.append(process.name)
        pending.remove(eligible)
        steps.append(
            {
                "title": f"让 {process.name} 完成",
                "detail": (
                    f"Need {_vector(needs[eligible])} ≤ Work {_vector(before)}；"
                    f"完成后归还已占资源 {_vector(allocations[eligible])}，"
                    f"Work = {_vector(work)}。"
                ),
                "values": {
                    "process": process.name,
                    "work_before": before,
                    "need": needs[eligible],
                    "released": allocations[eligible],
                    "work_after": list(work),
                },
            }
        )
    facts.update(sequence=sequence, final_work=work)
    assumptions.append("这是找到的一条安全序列；其他顺序也可能正确。")
    return {
        "status": "computed",
        "outcome": "request_safe" if problem.request else "safe",
        "summary": ("试分配后仍安全，可受理。" if problem.request else "状态安全。")
        + "一条安全序列："
        + " → ".join(sequence)
        + "。",
        "facts": facts,
        "steps": steps,
        "assumptions": assumptions,
    }


def _replacement(problem: ReplacementProblem) -> dict[str, Any]:
    frames: list[int | None] = [None] * problem.frame_count
    fifo = 0
    last_used: dict[int, int] = {}
    faults = 0
    steps: list[dict[str, Any]] = []
    for index, page in enumerate(problem.references):
        hit = page in frames
        evicted = None
        if not hit:
            faults += 1
            if None in frames:
                slot = frames.index(None)
            else:
                occupied = [value for value in frames if value is not None]
                if problem.algorithm == "FIFO":
                    slot = fifo
                    fifo = (fifo + 1) % problem.frame_count
                elif problem.algorithm == "LRU":
                    slot = min(range(problem.frame_count), key=lambda i: last_used[occupied[i]])
                else:
                    future = problem.references[index + 1 :]
                    slot = max(
                        range(problem.frame_count),
                        key=lambda i: (
                            future.index(occupied[i]) if occupied[i] in future else len(future)
                        ),
                    )
            evicted = frames[slot]
            frames[slot] = page
        last_used[page] = index
        detail = f"访问页 {page}，" + (
            "命中，不换页。"
            if hit
            else "缺页，" + (f"换出页 {evicted}。" if evicted is not None else "放入空页框。")
        )
        steps.append(
            {
                "title": f"第 {index + 1} 次访问",
                "detail": detail,
                "values": {
                    "reference": page,
                    "hit": hit,
                    "evicted": evicted,
                    "frames": list(frames),
                    "faults": faults,
                },
            }
        )
    return {
        "status": "computed",
        "outcome": "simulated",
        "summary": f"{problem.algorithm} 共缺页 {faults} 次，共访问 {len(problem.references)} 次。",
        "facts": {"faults": faults, "references": len(problem.references), "final_frames": frames},
        "steps": steps,
        "assumptions": [
            "开始时所有页框为空，空页框装入也计缺页。",
            {
                "FIFO": "先进先出；命中不会改变进入内存的先后顺序。",
                "LRU": "最近最久未使用；命中会更新最近使用时间。",
                "OPT": (
                    "用后续访问序列选择最晚再用或不再用的页；它用于理论比较，实际系统不能预知未来。"
                ),
            }[problem.algorithm],
            "存在并列选择时，本工具按页框顺序选择，轨迹可能不唯一。",
        ],
    }


def solve_study_problem(problem: StudyProblem) -> dict[str, Any]:
    payload = problem.model_dump(mode="json")
    fingerprint = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    result = (
        _paging(problem)
        if isinstance(problem, PagingProblem)
        else _banker(problem)
        if isinstance(problem, BankerProblem)
        else _replacement(problem)
    )
    return {
        "version": TOOL_VERSION,
        "kind": problem.kind,
        "input_fingerprint": fingerprint,
        "input": payload,
        **result,
    }
