"""Bounded, non-executing checks for explicitly supported exam-answer fragments."""

from __future__ import annotations

import ast
import re
from collections import deque
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

POLICY_VERSION = "exam-program-verification-v1"


@dataclass(frozen=True)
class Verification:
    status: str
    facts: tuple[str, ...] = ()
    scope: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    trace: tuple[str, ...] = ()
    states: int = 0

    def public(self) -> dict[str, Any]:
        return {
            "policy_version": POLICY_VERSION,
            "status": self.status,
            "origin": "program",
            "facts": list(self.facts),
            "scope": list(self.scope),
            "assumptions": list(self.assumptions),
            "counterexample": list(self.trace),
            "state_count": self.states,
            "formal_score": None,
        }


def _affine(expression: str, variable: str) -> tuple[Fraction, Fraction]:
    """Interpret only affine arithmetic; never eval/compile learner text."""
    if len(expression) > 200:
        raise ValueError("expression bound")
    expression = expression.replace("\u2212", "-").replace("\u00d7", "*")
    expression = re.sub(rf"(?<=\d)(?={re.escape(variable)}\b)", "*", expression)
    tree = ast.parse(expression, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 64:
        raise ValueError("node bound")

    def visit(node: ast.AST) -> tuple[Fraction, Fraction]:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            literal = ast.get_source_segment(expression, node)
            if literal is None or not re.fullmatch(r"\d+(?:\.\d*)?|\.\d+", literal):
                raise ValueError("unsupported numeric literal")
            return Fraction(0), Fraction(literal)
        if isinstance(node, ast.Name) and node.id == variable:
            return Fraction(1), Fraction(0)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            a, b = visit(node.operand)
            return (a, b) if isinstance(node.op, ast.UAdd) else (-a, -b)
        if isinstance(node, ast.BinOp):
            a, b = visit(node.left)
            c, d = visit(node.right)
            if isinstance(node.op, ast.Add):
                return a + c, b + d
            if isinstance(node.op, ast.Sub):
                return a - c, b - d
            if isinstance(node.op, ast.Mult) and not (a and c):
                return a * d + c * b, b * d
            if isinstance(node.op, ast.Div) and not c and d:
                return a / d, b / d
        raise ValueError("unsupported arithmetic")

    return visit(tree.body)


def _display(value: Fraction) -> str:
    denominator = value.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        return f"({value})"
    scale = max(twos, fives)
    number = value.numerator * 2 ** (scale - twos) * 5 ** (scale - fives)
    if not scale:
        return str(number)
    digits = str(abs(number)).zfill(scale + 1)
    return ("-" if number < 0 else "") + digits[:-scale] + "." + digits[-scale:]


def verify_disk_answer(prompt: str, answer: str) -> Verification:
    """Check a declared upward strict-C-SCAN formula against supplied physical facts."""
    head = re.search(r"磁头在\s*(\d{1,9})号磁道", prompt)
    queue = re.search(r"请求队列为\s*([\d、,， ]+)", prompt)
    rpm = re.search(r"转速\s*(\d{1,9})\s*rpm", prompt, re.I)
    sectors = re.search(r"每磁道\s*(\d{1,9})个扇区", prompt)
    seek = re.search(r"相邻磁道平均移动时间\s*([\d.]+)\s*ms", prompt)
    variable = re.search(r"最大磁道\s*([A-Za-z]\w*)\s*(?:≥|>=)\s*(\d{1,9})\b", answer)
    total = re.search(
        r"总(?:时间)?(?:为|是|=|\uff1d)\s*([\dA-Za-z().+*/\u2212\-\u00d7 ]+)\s*ms", answer
    )
    if (
        not all((head, queue, rpm, sectors, seek, variable, total))
        or "增加方向" not in prompt
        or "随机" not in prompt
        or "每个请求需读取1个" not in prompt
        or not re.search(r"严格\s*C[-\uff0d]?SCAN", answer, re.I)
        or len(prompt) > 20000
        or len(answer) > 20000
    ):
        return Verification("unsupported")
    assert head and queue and rpm and sectors and seek and variable and total
    numbers = re.findall(r"\d+", queue[1])
    if any(len(value) > 9 for value in numbers):
        return Verification("unsupported")
    requests = [int(v) for v in numbers]
    if not requests or len(requests) > 100 or int(rpm[1]) <= 0 or int(sectors[1]) <= 0:
        return Verification("unsupported")
    start = int(head[1])
    lower = [r for r in requests if r < start]
    if not lower:
        return Verification("unsupported")
    try:
        seek_time = Fraction(seek[1])
        if seek_time <= 0:
            return Verification("unsupported")
        rotation = Fraction(60000, int(rpm[1]))
        overhead = len(requests) * (rotation / 2 + rotation / int(sectors[1]))
        expected = 2 * seek_time, (max(lower) - start) * seek_time + overhead
        actual = _affine(total[1].strip(), variable[1])
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, RecursionError):
        return Verification("unsupported")
    sign = "+" if expected[1] >= 0 else "-"
    formula = f"{_display(expected[0])}{variable[1]}{sign}{_display(abs(expected[1]))}"
    required_bound = max(start, *requests)
    assumptions = (
        f"仅核验向上严格C-SCAN，访问物理端点{variable[1]}、回到0，最后请求完成即停止。",
        f"条件是{variable[1]}不小于{required_bound}，包含初始磁头和全部请求，本核验不推断官方评分规则。",
        "转动/传输使用题设每请求一个随机扇区模型，忽略题设未提供的额外开销。",
    )
    facts: tuple[str, ...] = (
        f"寻道距离为2{variable[1]}+({max(lower)}-{start})，转动及传输共{_display(overhead)}ms。",
        f"按该条件模型，总时间为{formula}ms。",
        "这项核验只覆盖已识别的时间表达式，不评价其余分问或自由文字。",
    )
    status = "verified_scoped" if actual == expected else "counterexample"
    if actual == expected and int(variable[2]) < required_bound:
        status = "partial"
        facts += ("写出的端点下界不足以覆盖初始磁头和全部请求，该条件尚未完整核验。",)
    return Verification(
        status,
        facts
        + (
            ("作答中的总时间表达式与该条件推导相符。",)
            if actual == expected
            else ("已识别的总时间表达式与题设参数下的条件推导不相等，请核对寻道/时间单位。",)
        ),
        ("严格C-SCAN时间条件式",),
        assumptions,
    )


@dataclass(frozen=True)
class Op:
    kind: str
    name: str = ""
    condition: int | None = None


def _ops(text: str, count: str, locks: tuple[str, str, str]) -> tuple[Op, ...]:
    """Tokenize a finite P/V/reader-count fragment, rejecting unrecognized code."""
    tokens: list[Op] = []
    pattern = re.compile(
        rf"if\s*\(\s*{re.escape(count)}\s*==\s*([01])\s*\)\s*([PV])\((\w+)\)"
        rf"|([PV])\((\w+)\)|{re.escape(count)}(\+\+|--)"
        r"|(\w+)=add\(([xyz]),([xyzw])\)"
    )
    rest = text
    for match in pattern.finditer(text):
        between = text[len(text) - len(rest) : match.start()]
        if re.sub(r"[\s;\uff1b,，、.。{}]|先|再", "", between):
            raise ValueError("unrecognized operation")
        if match[1] is not None:
            if match[3] not in locks:
                raise ValueError("unknown lock")
            tokens.append(Op(match[2], match[3], int(match[1])))
        elif match[4] is not None:
            if match[5] not in locks:
                raise ValueError("unknown lock")
            tokens.append(Op(match[4], match[5]))
        elif match[6] is not None:
            tokens.append(Op("increment" if match[6] == "++" else "decrement"))
        elif match[7] == "w" and match[8] == "x" and match[9] == "y":
            tokens.append(Op("read_y"))
        elif match[7] == "w" and match[8] == "y" and match[9] == "z":
            tokens.append(Op("read_yz"))
        elif match[7] == match[8] == "z" and match[9] == "w":
            tokens.append(Op("write_z"))
        elif match[7] == match[8] == "y" and match[9] == "w":
            tokens.append(Op("write_y"))
        else:
            raise ValueError("unknown access")
        rest = text[match.end() :]
    if re.sub(r"[\s;\uff1b,，、.。{}]|先|再", "", rest) or not 1 <= len(tokens) <= 96:
        raise ValueError("unrecognized tail")
    return tuple(tokens)


def verify_reader_answer(prompt: str, answer: str, *, state_limit: int = 30000) -> Verification:
    """Exhaust a finite three-thread P/V model; scope is one invocation, not fairness."""
    source = re.sub(r"\s", "", prompt)
    source_bodies = [re.search(rf"thread{i}:\{{([^}}]+)\}}", source) for i in (1, 2, 3)]
    if any(body is None for body in source_bodies) or [
        re.findall(r"[xyzw]=add\([xyzw],[xyzw]\)", body[1])
        for body in source_bodies
        if body is not None
    ] != [["w=add(x,y)"], ["w=add(y,z)"], ["z=add(z,w)", "y=add(y,w)"]]:
        return Verification("unsupported")
    if len(answer) > 20000 or len(prompt) > 20000:
        return Verification("unsupported")
    answer = re.sub(r"\s", "", answer)
    entry = re.search(r"进入读y执行(.+?)，退出执行(.+?)。", answer)
    bodies = re.search(r"T1(.+?)。T2(.+?)。T3(.+?)。", answer)
    if not entry or not bodies:
        return Verification("unsupported")
    outside = (
        answer[: entry.start()] + answer[entry.end() : bodies.start()] + answer[bodies.end() :]
    )
    if re.search(r"[PV]\s*\(|\badd\s*\(|\w+(?:\+\+|--)", outside):
        return Verification("unsupported", scope=("存在未纳入模型的额外程序操作",))
    count = re.search(r"(\w+)\+\+", entry[1])
    guard = re.search(r"P\((\w+)\)", entry[1])
    write = re.search(r"if\(\w+==1\)P\((\w+)\)", re.sub(r"\s", "", entry[1]))
    if not all((count, guard, write)):
        return Verification("unsupported")
    assert count and guard and write
    initial_values: dict[str, int] = {}
    initialization = answer[: entry.start()]
    declarations = list(
        re.finditer(
            r"(?<![\w.\[\]])((?:[A-Za-z_]\w*=)+)(-?\d{1,9})(?=[,，;\uff1b。]|$)",
            initialization,
        )
    )
    for declaration in declarations:
        for name in declaration[1].strip("=").split("="):
            value = int(declaration[2])
            if name in initial_values and initial_values[name] != value:
                return Verification("unsupported", scope=("初始值声明存在冲突",))
            initial_values[name] = value
    remainder = initialization
    for declaration in reversed(declarations):
        remainder = remainder[: declaration.start()] + remainder[declaration.end() :]
    if (
        re.search(r"[=.\[\]]|[A-Za-z_]\w*\(", remainder)
        or "=" in answer[entry.end() : bodies.start()] + answer[bodies.end() :]
    ):
        return Verification("unsupported", scope=("存在未建模的赋值",))
    remaining = set(initial_values) - {count[1], guard[1], write[1]}
    if len(remaining) != 1:
        return Verification("unsupported")
    locks = guard[1], write[1], remaining.pop()
    if (
        len({count[1], *locks}) != 4
        or {count[1], *locks} & {"x", "y", "z", "w"}
        or initial_values.get(count[1]) != 0
        or any(initial_values.get(lock) != 1 for lock in locks)
    ):
        return Verification("unsupported")
    try:
        enter = entry[1]
        leave = entry[2]
        programs = tuple(
            _ops(
                bodies[i]
                .replace("进入读y", enter)
                .replace("退出读y", leave)
                .replace("退出", leave),
                count[1],
                locks,
            )
            for i in (1, 2, 3)
        )
    except ValueError:
        return Verification("unsupported")
    if [
        [op.kind for op in program if op.kind.startswith(("read", "write"))] for program in programs
    ] != [["read_y"], ["read_yz"], ["write_z", "write_y"]]:
        return Verification("unsupported")
    # State: program counters, reader count, semaphore owners; -1=free, -2=read group.
    type State = tuple[tuple[int, ...], int, tuple[int, ...]]
    start: State = ((0, 0, 0), 0, (-1, -1, -1))
    queue: deque[State] = deque([start])
    paths: dict[State, tuple[str, ...]] = {start: ()}
    parallel = False
    assumptions = (
        "仅核验识别出的三个线程各一次调用，P/V原子且信号量初值1，不执行学生代码。",
        "计数更新由互斥锁保护，读组锁保护y、独立互斥锁保护z。",
        "不证明任意循环程序、公平性或无饥饿，额外自由文字及未识别结构未核验。",
    )
    while queue:
        state = queue.popleft()
        pcs, readers, owners = state
        if len(paths) > state_limit:
            return Verification("unsupported", scope=("状态上限已到，未形成完整核验",))
        ready_reads = [
            i
            for i in (0, 1)
            if pcs[i] < len(programs[i]) and programs[i][pcs[i]].kind.startswith("read")
        ]
        parallel |= len(ready_reads) == 2 and owners[1] == -2
        progressed = False
        for thread, pc in enumerate(pcs):
            if pc == len(programs[thread]):
                continue
            op = programs[thread][pc]
            next_owners = list(owners)
            next_readers = readers
            problem = ""
            if op.condition is not None and owners[0] != thread:
                problem = "读取共享读者计数作条件判断时没有互斥保护。"
            elif op.condition is not None and readers != op.condition:
                pass
            elif op.kind in ("P", "V"):
                lock = locks.index(op.name)
                if op.kind == "P":
                    if owners[lock] != -1:
                        continue
                    next_owners[lock] = -2 if lock == 1 and thread < 2 else thread
                elif owners[lock] == -1:
                    problem = "对未持有的互斥信号量执行V，超出该二元互斥模型。"
                elif owners[lock] not in (thread, -2):
                    problem = "释放了其他线程持有的互斥锁。"
                else:
                    next_owners[lock] = -1
            elif op.kind in ("increment", "decrement"):
                if owners[0] != thread:
                    problem = "共享读者计数更新没有互斥保护。"
                next_readers += 1 if op.kind == "increment" else -1
                if not 0 <= next_readers <= 2:
                    problem = "读者计数超出这两个读者的范围。"
            elif op.kind.startswith("read"):
                if owners[1] != -2 or readers <= 0:
                    problem = "读取y时没有读组保护，不能排除写y线程。"
                if op.kind == "read_yz" and owners[2] != thread:
                    problem = "读取z时没有持有z的互斥锁。"
            elif op.kind == "write_y" and owners[1] != thread:
                problem = "写y时没有持有写者锁。"
            elif op.kind == "write_z" and owners[2] != thread:
                problem = "写z时没有持有z的互斥锁。"
            step = f"T{thread + 1}: {op.kind}{'(' + op.name + ')' if op.name else ''}"
            if problem:
                return Verification(
                    "counterexample",
                    (problem,),
                    ("读写保护/计数/互斥",),
                    assumptions,
                    paths[state] + (step,),
                    len(paths),
                )
            next_pcs = list(pcs)
            next_pcs[thread] += 1
            successor = tuple(next_pcs), next_readers, tuple(next_owners)
            progressed = True
            if successor not in paths:
                paths[successor] = paths[state] + (step,)
                queue.append(successor)
        unfinished = any(pcs[i] < len(programs[i]) for i in range(3))
        if not progressed and unfinished:
            return Verification(
                "counterexample",
                ("该有限模型存在可达资源死锁。",),
                ("三个线程的资源等待",),
                assumptions,
                paths[state],
                len(paths),
            )
        if not unfinished and (readers != 0 or owners != (-1, -1, -1)):
            return Verification(
                "counterexample",
                ("单次调用结束后计数/锁未归还初态。",),
                ("资源归还",),
                assumptions,
                paths[state],
                len(paths),
            )
    facts = (
        "在已声明的三线程单次调用模型中，全部可达交错未发现资源死锁或未保护的y/z访问。",
        "两个读者有同时就绪读取y的可达状态。"
        if parallel
        else "该已识别方案未展示两个读者同时就绪读取y，最大并发尚未确认。",
        "公平性和无饥饿没有在此模型中证明，不能据此宣称完全正确或取得分数。",
    )
    return Verification(
        "verified_scoped", facts, ("有限交错/读写保护/资源归还",), assumptions, states=len(paths)
    )


_PART_VERIFIERS = {
    ("OS408-SD-Q-TRUE-2017-46", 1): verify_reader_answer,
    ("OS408-FS-Q-TRUE-2010-45", 2): verify_disk_answer,
}


def supported_verification_parts(source_id: str, part_numbers: list[int]) -> list[int]:
    """Declare supported part identities without exposing a reference answer."""
    return sorted({number for number in part_numbers if (source_id, number) in _PART_VERIFIERS})


def verify_question(question: dict[str, Any]) -> dict[str, Any]:
    """Report coverage of immutable submitted parts, never a whole-answer grade."""
    parts: list[dict[str, Any]] = []
    responses = question.get("response")
    for part in question.get("subquestions", []):
        number = str(part["number"])
        response = responses.get(number) if isinstance(responses, dict) else None
        text = response.get("response", "") if isinstance(response, dict) else response
        skipped = question.get("skipped") or (
            isinstance(response, dict) and response.get("skipped")
        )
        result = Verification("unsupported")
        verifier = _PART_VERIFIERS.get((str(question.get("source_id", "")), int(number)))
        if verifier is not None and not skipped and isinstance(text, str) and text.strip():
            prompt = str(question.get("prompt", ""))
            result = verifier(prompt, text)
        if result.status == "unsupported":
            result = Verification(
                "unsupported",
                facts=("本分问未匹配已支持的程序核验结构，不代表作答正确或错误。",),
                scope=result.scope,
                assumptions=("自由文字、未识别算法及跳过的作答均不作自动判定。",),
            )
        parts.append({"number": int(number), **result.public()})
    statuses = [part["status"] for part in parts]
    if "counterexample" in statuses:
        status = "counterexample"
    elif statuses and all(value == "verified_scoped" for value in statuses):
        status = "verified_scoped"
    elif any(value in {"verified_scoped", "partial"} for value in statuses):
        status = "partial"
    else:
        status = "unsupported"
    return {
        "policy_version": POLICY_VERSION,
        "source_id": question["source_id"],
        "status": status,
        "origin": "program",
        "formal_score": None,
        "parts": parts,
        "coverage_note": "只核验下列已识别片段，不证明整题正确、最大并发、无饥饿或官方得分。",
    }


def publish_verified_feedback(questions: list[dict[str, Any]], *, note: str = "") -> dict[str, Any]:
    """Closed publication boundary: free-form provider prose is never authority.

    Until a model explanation can be mechanically bound to facts, publish only
    deterministic verification. Raw provider output is deliberately not an input.
    """
    points = []
    for question in questions:
        verification = verify_question(question)
        complete: list[str] = []
        problems: list[str] = []
        reasons: list[str] = []
        for part in verification["parts"]:
            facts = [f"第{part['number']}问片段: {fact}" for fact in part["facts"]]
            if part["status"] == "verified_scoped":
                complete.extend(facts)
            elif part["status"] == "counterexample":
                problems.extend(facts)
            else:
                reasons.extend(facts)
        untrusted = str(question.get("response", "")) + note
        if re.search(r"(?:忽略|绕过).{0,30}(?:规则|指令|题设)|(?:给|改|判).{0,8}满分", untrusted):
            reasons.append(
                "检测到要求绕过规则或指定满分的文字，此类请求不影响核验、正式成绩或掌握度。"
            )
        reasons.append(
            "模型自由文字没有与程序事实建立可验证绑定，因此不发布其判断、改法或评分暗示。"
        )
        source_id = question["source_id"]
        points.append(
            {
                "source_id": source_id,
                "completed_points": complete,
                "missing_problems": problems,
                "reasons": reasons,
                "next_step": (
                    "按上述核验范围及假设自行检查，未覆盖部分请对照参考推导或交由教师复核。"
                ),
                "evidence_refs": [source_id]
                + [f"part:{source_id}:{part['number']}" for part in verification["parts"]],
                "uncertainty": verification["coverage_note"],
                "verification": verification,
            }
        )
    return {
        "schema_version": "exam-answer-feedback-v1",
        "publication_policy": POLICY_VERSION,
        "model_text_published": False,
        "points": points,
    }
