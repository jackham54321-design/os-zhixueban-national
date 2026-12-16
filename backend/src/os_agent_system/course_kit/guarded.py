"""Optional, fail-soft editing of a single immutable portable draft."""

# ruff: noqa: RUF001
from __future__ import annotations

import re
import secrets
from typing import Any

from .author import STAGES, Unit
from .blueprint import outline
from .checks import arithmetic_warning
from .mentor import Generate
from .portable import Data
from .verification import ask, collect, select

DRAFT = re.compile(
    r"让我(?:重|改|修)|等等[，,]|修正[后为]|此处应改|正确项应为|重新设计题|调整题目|原选项有误"
)
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]|\t(?:imes|heta|ext)\b|\n(?:eq|u)\b")
REASONS = {"key", "math", "premise", "scope", "ambiguity", "explanation", "leak"}


def signals(card: list[str]) -> list[str]:
    stem, right, wrong, why = card
    out = []
    if DRAFT.search(" ".join(card)):
        out.append("出现改稿痕迹")
    if CONTROL.search(" ".join(card)):
        out.append("公式转义异常")
    if arithmetic_warning(right) or arithmetic_warning(why):
        out.append("等式复算不一致")
    if right.rstrip("。 .") == wrong.rstrip("。 ."):
        out.append("选项等值")
    if re.search(r"(选项\s*[AB甲乙]|正确答案[是为])", stem):
        out.append("题干可能泄露选项")
    return out


def source_context(data: Data, index: int, unit: Unit) -> dict[str, Data]:
    pool = collect(data, index)
    selection = select(pool, unit)
    # Match original numbered citations before adding further retrieved context.
    output = {}
    for n, text in enumerate(unit.body.split("\n\n"), 1):
        parent = next((v for v in pool.values() if v["kind"] == "book" and text in v["text"]), None)
        if parent:
            output[str(n)] = {**parent, "text": text}
    seen = {v["text"] for v in output.values()}
    n = len(unit.body.split("\n\n"))
    for v in selection.values():
        if v["text"] not in seen and v["kind"] != "exercises":
            n += 1
            output[str(n)] = v
            seen.add(v["text"])
            if sum(len(x["text"]) for x in output.values()) >= 12500:
                break
    return output


def propose(unit: Unit, evidence: Data, syllabus: list[str], critic: Generate) -> Data:
    raw = ask(
        critic,
        "你是独立课程编辑。逐题核算并找具体反例。题列为[题干,标答,干扰项,解析]。"
        "尤其核实有无隐含初态、数量或概率条件、单位、结论强度、限定范围、两个选项都成立或都错、"
        "标答与解释相反、计算过程改过题、未提供的图或段落使题目无法独立作答。"
        "检验拟定答案是否从证据必然推出，先独立还原定义、条件和单位，质疑以相关替代机制、用局部信息"
        "断言全局结果、把代码的特定配置当一般定律。若可构造第二个合理结果，必须补足假设。"
        "不因措辞、引用编号本身、题目简单或证据节选不全改题。只改能指出具体反例或矛盾的实质错误。"
        "保留考点、题型与难度，迁移题仍需在新情境应用，不降为背定义。保持所有正确字段原样。"
        "每个键返回对象，goal 具体考点，source 为支持该考点的 passages 编号，找不到填0。"
        "无实错 code=ok。实错 code 限 key/math/premise/scope/ambiguity/explanation/leak，"
        "reason 写明确证据或反例，fix 必须给出完整修正版四字符串数组，顺序严格为"
        "[原题干或补充最低必要条件的题干,正确答案,干扰项,简洁理由]。不要在题干里列候选。"
        "不引入内部段号或编辑备注，公式用纯文本。只输出包含 diagnose、foundation、stretch、recall "
        '四键的 JSON，每个对象格式 {"goal":"考点","source":1,"code":"ok","reason":"","fix":[]}。',
        dict(outline=syllabus, items={s: getattr(unit, s) for s in STAGES}, passages=evidence),
    )
    return raw


def second_pass(pairs: Data, evidence: Data, confirm: Generate) -> Data:
    return ask(
        confirm,
        "独立复核成对候选，版本顺序随机。每项为[题干,正确项,错误项,解释]。分别判断 X 和 Y，"
        "不要因为某一项更长或流畅而偏好它。对数学逐项复算；对机制尝试条件反例；"
        "对归因、定义、唯一性和解释严格查证；仅文字风格或附加出处不同都判有效。"
        "缺必要前提、错答、多解、标答同解释矛盾、脱离上下文不能作答均判错误。"
        "若改变核心目标、难度明显降低或泄露答案，same=false。补足假设或修正数字仍考同一能力则"
        "same=true。证据不够不可判优。输出和 items 键名完全相同的一层对象，每个键的值是"
        '{"X":"valid","Y":"wrong","same":true,"why":"具体理由"}，'
        "X、Y 各取 valid、wrong、unknown。两个都对或都错时如实标注。",
        dict(items=pairs, passages=evidence),
    )


def enhance(
    data: Data, index: int, unit: Unit, critic: Generate, confirm: Generate
) -> dict[str, Any]:
    original = {s: list(getattr(unit, s)) for s in STAGES}
    checks: Data = {}
    for s, card in original.items():
        reasons = signals(card)
        checks[s] = dict(
            priority=bool(reasons),
            agree=not reasons,
            proof=None,
            goal="",
            note="；".join(reasons) if reasons else "未发现程序可确定的冲突",
            state="local",
        )
    report: Data = dict(
        unit=unit,
        original=original,
        checks=checks,
        guarded=True,
        outline=[],
        adopted=False,
        status="unavailable",
        changed=[],
    )
    try:
        evidence = source_context(data, index, unit)
        syllabus = outline(data, index)
        report["outline"] = syllabus
        if not evidence:
            return report
        raw = propose(unit, evidence, syllabus, critic)
    except (ValueError, RuntimeError, TimeoutError, OSError, RecursionError):
        return report
    pairs: Data = {}
    order = {}
    report["status"] = "complete"
    for s, card in original.items():
        check = checks[s]
        entry = raw.get(s)
        if not isinstance(entry, dict) or not isinstance(entry.get("code"), str):
            report["status"] = "partial"
            continue
        goal = entry.get("goal")
        proof = evidence.get(str(entry.get("source")))
        check.update(goal=goal[:100] if isinstance(goal, str) else "", proof=proof)
        code = entry["code"]
        if code == "ok":
            check["state"] = "checked"
            continue
        reason = entry.get("reason")
        fix = entry.get("fix")
        if code not in REASONS or not isinstance(reason, str) or not reason.strip():
            report["status"] = "partial"
            continue
        if not (
            proof
            and isinstance(fix, list)
            and len(fix) == 4
            and all(isinstance(t, str) and 0 < len(t.strip()) <= 500 for t in fix)
            and not signals(fix)
            and fix != card
        ):
            check.update(priority=True, agree=False, state="review", note=reason[:300])
            continue
        try:
            candidate = Unit.model_validate({**unit.model_dump(), s: fix})
        except ValueError:
            check.update(priority=True, agree=False, state="review", note=reason[:300])
            continue
        side = secrets.choice(("X", "Y"))
        other = "Y" if side == "X" else "X"
        order[s] = (side, other)
        pairs[s] = {k: card if k == side else list(getattr(candidate, s)) for k in ("X", "Y")}
        check.update(state="review", note=reason[:300], priority=True, agree=False)
    if not pairs:
        return report
    try:
        verdict = second_pass(pairs, evidence, confirm)
    except (ValueError, RuntimeError, TimeoutError, OSError, RecursionError):
        report["status"] = "partial"
        return report
    for s, options in pairs.items():
        old, new = order[s]
        judgement = verdict.get(s)
        if not isinstance(judgement, dict):
            report["status"] = "partial"
            continue
        why = judgement.get("why")
        if not isinstance(why, str) or not why.strip() or judgement.get("same") is not True:
            continue
        if judgement.get(old) == "valid" and not signals(original[s]):
            checks[s].update(
                priority=False, agree=True, state="retained", note="复核未确认错误，保留原题"
            )
        if judgement.get(old) != "wrong" or judgement.get(new) != "valid":
            continue
        try:
            report["unit"] = Unit.model_validate({**report["unit"].model_dump(), s: options[new]})
        except ValueError:
            continue
        checks[s].update(state="patched", note=checks[s]["note"] + "。复核意见：" + why[:200])
        report["changed"].append(s)
        report["adopted"] = True
    return report
