"""Runtime for a reviewed course set. Server owns answers, progress and scoped retrieval."""

# ruff: noqa: RUF001
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any

from os_agent_system.modules.qa.course_agent_retrieval import BM25Index, RetrievalDocument

from . import Probe, progress, route
from .author import Unit, digest, validate
from .labs import LABS
from .mentor import Generate, explain
from .pack import Lesson

State = dict[str, Any]


class Changed(ValueError):
    pass


class Classroom:
    def __init__(self, units: list[Unit], db: Path, generate: Generate | None = None):
        self.units = validate(units)
        # Adding another course must not strand an existing delayed review.
        self.revisions = {u.key: digest([u]) for u in units}
        self.db = db
        self.generate = generate
        self.salt = secrets.token_hex(32)
        with closing(sqlite3.connect(db)) as con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS practice (learner TEXT, revision TEXT, "
                "lesson TEXT, state TEXT NOT NULL, PRIMARY KEY(learner,revision,lesson))"
            )
        self.index = {
            course: BM25Index(
                [
                    RetrievalDocument(u.key, " ".join([u.title, *u.terms, u.body]))
                    for u in units
                    if u.course == course
                ]
            )
            for course in {u.course for u in units}
        }

    def records(self, learner: str) -> dict[str, State]:
        with closing(sqlite3.connect(self.db)) as con:
            return {
                k: json.loads(v)
                for k, revision, v in con.execute(
                    "SELECT lesson,revision,state FROM practice WHERE learner=?", (learner,)
                )
                if self.revisions.get(k) == revision
            }

    def quiz(self, learner: str, key: str, state: State, now: int) -> State:
        hist = state.get("outcomes", [])
        phase = state.get("phase", "diagnose")
        if phase in ("done", "relearn"):
            return dict(phase=phase)
        if state.get("due", 0) > now:
            return dict(phase="waiting", due=state["due"])
        stage = route(hist)
        card = Probe(*getattr(self.units[key], stage))
        seed = hashlib.sha256(
            json.dumps([self.salt, self.revisions[key], learner, key, state]).encode()
        ).hexdigest()
        view, _ = card.present(seed, len(hist))
        return dict(**view, phase=stage, key=seed)

    def answer(self, learner: str, key: str, ticket: str, choice: int | None, now: int) -> State:
        args = (learner, self.revisions[key], key)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute(
                "SELECT state FROM practice WHERE learner=? AND revision=? AND lesson=?", args
            ).fetchone()
            state = json.loads(row[0]) if row else {}
            view = self.quiz(learner, key, state, now)
            if not ticket or ticket != view.get("key"):
                raise Changed("进度已更新，请重新打开本节")
            if choice is not None and (type(choice) is not int or choice not in (0, 1)):
                raise ValueError("选择无效")
            u = self.units[key]
            card = Probe(*getattr(u, view["phase"]))
            ok = None if choice is None else view["choices"][choice] == card.answer
            history = [*state.get("outcomes", []), ok]
            next_phase, due = progress(history, now)
            new = dict(outcomes=history, phase=next_phase, due=due, last=now)
            con.execute(
                "INSERT OR REPLACE INTO practice VALUES (?,?,?,?)", (*args, json.dumps(new))
            )
            return dict(
                matched=ok,
                answer=card.answer,
                why=card.reason,
                contrast=[] if ok else [u.misconception, u.correction],
                experiment=u.contrast.model_dump() if u.contrast and ok is not True else None,
            )

    def advise(self, key: str, records: dict[str, State], cross: bool, now: int) -> State:
        """Never infer a prerequisite failure solely from a downstream error."""
        course = self.units[key].course

        def visible(k: str) -> bool:
            return cross or self.units[k].course == course

        due = sorted(
            (s["due"], k) for k, s in records.items() if visible(k) and 0 < s["due"] <= now
        )
        if due:
            return dict(target=due[0][1], reason="已经间隔一天，先不看提示，独立试一道新题。")
        path = [key]
        seen = set()

        def need(k: str) -> list[str]:
            if k in seen:
                return []
            seen.add(k)
            hist = records.get(k, {}).get("outcomes", [])
            if hist and hist[-1] is True:
                return []
            for prior in self.units[k].requires:
                if not visible(prior):
                    continue
                evidence = records.get(prior, {}).get("outcomes", [])
                if evidence and evidence[-1] is not True:
                    return [k, *need(prior)] if prior not in seen else [k]
            return [k]

        history = records.get(key, {}).get("outcomes", [])
        if not history or history[-1] is not True:
            path = need(key)
            if len(path) > 1:
                prior = path[-1]
                attempts = records[prior]["outcomes"]
                count = sum(x is False for x in attempts)
                status = f"有 {count} 次答错" if attempts[-1] is False else "上次选择了没把握"
                return dict(
                    target=prior, reason=f"先修课{status}，建议先复核，再回到当前问题。", path=path
                )
            if history:
                for prior in self.units[key].requires:
                    if visible(prior) and prior not in records:
                        return dict(
                            target=prior,
                            reason="还没有先修练习证据，先做一次判断再决定是否补学。",
                            path=[key, prior],
                        )
        if records.get(key, {}).get("phase") == "transfer":
            return dict(
                target=key,
                reason="换个情境独立验证。"
                if history[-1]
                else "先比较容易混淆的两个条件，再试基础题。",
            )
        if history and history[-1] is True:
            for k, u in self.units.items():
                if (
                    visible(k)
                    and key in u.requires
                    and records.get(k, {}).get("phase") == "transfer"
                ):
                    return dict(target=k, reason="先修练习刚答对了，回到尚未完成的应用题。")
        if records.get(key, {}).get("phase") in ("done", "relearn", "recall", "retry"):
            for other, item in self.units.items():
                if (
                    history
                    and history[-1] is True
                    and visible(other)
                    and other not in records
                    and key in item.requires
                ):
                    return dict(target=other, reason="把刚练过的概念用到另一节，先试一次独立判断。")
            return {}
        return dict(target=key, reason="先独立判断，再按结果安排下一步。")

    def view(self, learner: str, key: str, cross: bool) -> State:
        u = self.units[key]
        records = self.records(learner)
        now = int(time.time())
        lab = LABS.get(u.lab)
        state = records.get(key, {})
        history = state.get("outcomes", [])
        practice = bool(history and history[-1] is not True and state.get("phase") == "transfer")
        return dict(
            experiment=u.contrast.model_dump() if u.contrast and practice else None,
            lessons=list(self.units),
            current=key,
            body=u.body,
            source=u.source,
            terms=u.terms,
            requires=[k for k in u.requires if cross or self.units[k].course == u.course],
            lab=dict(title=lab.title, hint=lab.hint, sample=lab.sample) if lab else None,
            quiz=self.quiz(learner, key, records.get(key, {}), now),
            advice=self.advise(key, records, cross, now),
            live=self.generate is not None,
        )

    def ask(self, learner: str, key: str, question: str, live: bool) -> State:
        u = self.units[key]
        matches = self.index[u.course].rank(question, limit=3)
        explicit = [k for k in matches if self.units[k].title in question]
        related = [
            k
            for k in matches
            if any(t.casefold() in question.casefold() for t in self.units[k].terms)
        ]
        selected = (explicit or related or [key])[0]
        unit = self.units[selected]
        reply: State = dict(
            lesson=selected,
            source=unit.source,
            quote=unit.quote,
            text=unit.correction,
            follow_up="想试一道独立判断题吗？",
            mode="教师核对卡",
        )
        lab = LABS.get(unit.lab)
        inputs = re.search(r"【([^】]+)】", question)
        if lab and (
            inputs or any(t in question for t in ("演示", "动画", "模拟", "推演", "走一遍"))
        ):
            value = inputs[1] if inputs else lab.sample
            frames = lab.run(value)
            reply.update(frames=frames, sample=value, lab=lab.title, example=not inputs)
        if live and self.generate:
            history = self.records(learner).get(selected, {}).get("outcomes", [])
            instruction = (
                "请先讲一个易混的条件。" if history and not history[-1] else "请引导独立判断。"
            )
            if "frames" in reply:
                last = reply["frames"][-1]
                instruction += (
                    "\n仅解释以下课程程序的运行结果。"
                    + ("示例参数" if reply["example"] else "题设参数")
                    + reply["sample"]
                    + "，末步为"
                    + json.dumps(last, ensure_ascii=False)
                )
            try:
                answer = explain(
                    Lesson(unit.title, unit.body, unit.source),
                    question + "\n" + instruction,
                    self.generate,
                )
                reply.update(asdict(answer), mode="AI 讲解")
            except (ValueError, RuntimeError, TimeoutError):
                reply["mode"] = "未得到可核验的回答，已回到教师核对卡"
        return reply
