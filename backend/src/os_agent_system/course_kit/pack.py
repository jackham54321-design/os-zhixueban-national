"""Offline adapter for trusted teaching material. Never executes Markdown or imports plugins."""

# ruff: noqa: RUF001
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import Lens, Probe, progress, route


@dataclass(frozen=True)
class Lesson:
    title: str
    excerpt: str
    source: str
    lens: Lens | None = None
    diagnosis: Probe | None = None
    foundation: Probe | None = None
    recall: Probe | None = None
    prerequisite: str = ""

    def probes(self) -> dict[str, Probe]:
        if not self.lens and not any((self.diagnosis, self.foundation, self.recall)):
            return {}
        if not (self.lens and self.diagnosis and self.foundation and self.recall):
            raise ValueError(f"{self.title} 缺少练习")
        result = {
            "diagnose": self.diagnosis,
            "foundation": self.foundation,
            "stretch": self.lens.stretch,
            "recall": self.recall,
        }
        if len({q.question.strip().rstrip("？?") for q in result.values()}) != 4:
            raise ValueError(f"{self.title} 题目重复")
        return result


def annotated(title: str, text: str, source: str, lines: list[str]) -> Lesson:
    fields = {}
    for line in lines:
        name, sep, value = line.partition("=")
        name = name.strip()
        if not sep or not value.strip() or name in fields:
            raise ValueError(f"{source} 标注字段无效或重复 {name}")
        fields[name] = value.strip()
    required = {"关键词", "对照", "诊断", "基础", "进阶", "隔日"}
    if fields.keys() - {"先修"} != required:
        raise ValueError(f"{source} 缺少或未知字段 {sorted(required ^ (fields.keys() - {'先修'}))}")

    def parts(key: str, count: int) -> list[str]:
        values = [s.strip() for s in fields[key].split("|")]
        if len(values) != count:
            raise ValueError(f"{source} 的 {key} 需要 {count} 列")
        return values

    def probe(name: str) -> Probe:
        question, answer, alternative, reason = parts(name, 4)
        return Probe(question, answer, alternative, reason)

    terms = tuple(t.strip() for t in re.split("[,，]", fields["关键词"]))
    if not any(t.casefold() in text.casefold() for t in terms if t):
        raise ValueError(f"{source} 正文未出现任何标注关键词")
    left, right = parts("对照", 2)
    lens = Lens(terms, left, right, probe("进阶"))
    return Lesson(
        title,
        text,
        source,
        lens,
        probe("诊断"),
        probe("基础"),
        probe("隔日"),
        fields.get("先修", ""),
    )


def read_notes(path: Path) -> tuple[str, list[Lesson]]:
    """One title, one or more ## lessons. Fenced code is literal, never a lesson."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    title, heading = path.stem, ""
    start = 0
    body: list[str] = []
    block: list[str] | None = None
    fence = ""
    in_tutor = False
    lessons = []

    def flush() -> None:
        excerpt = "\n".join(body).strip()
        source = f"{path.name} · 第 {start} 行"
        if not excerpt:
            raise ValueError(f"{source} 缺少正文")
        lessons.append(
            Lesson(heading, excerpt, source)
            if block is None
            else annotated(heading, excerpt, source, block)
        )

    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if fence:
            if stripped == fence:
                if not in_tutor:
                    body.append(line)
                fence = ""
            elif in_tutor:
                if stripped and block is not None:
                    block.append(stripped)
            else:
                body.append(line)
        elif stripped.startswith(("```", "~~~")):
            in_tutor = stripped == "```tutor"
            fence = stripped[:3]
            if in_tutor:
                if block is not None or not heading:
                    raise ValueError(f"第 {i} 行，标注须位于唯一的小节内")
                block = []
            else:
                body.append(line)
        elif line.startswith("# ") and not heading:
            title = line[2:].strip()
        elif line.startswith("## "):
            if heading:
                flush()
            elif any(x.strip() for x in body):
                # Preserve a preface as reference material, without inventing test answers.
                heading, start = "导读", 1
                flush()
            heading, start, body, block = line[3:].strip(), i, [], None
            if not heading:
                raise ValueError(f"第 {i} 行，缺少标题")
        else:
            body.append(line)
    if fence:
        raise ValueError("代码块未闭合")
    if not heading:
        heading, start = title, 1
    flush()
    return title, lessons


def compile_pack(title: str, lessons: list[Lesson]) -> dict[str, Any]:
    indexed = {unit.title: unit for unit in lessons}
    if not lessons or len(indexed) != len(lessons) or not title.strip() or "" in indexed:
        raise ValueError("课程与小节需要唯一的非空标题")
    materials = []
    for lesson in lessons:
        prior, seen = lesson.prerequisite, {lesson.title}
        while prior:
            if prior not in indexed or prior in seen:
                raise ValueError(f"{lesson.title} 的先修引用无效或存在环 {prior}")
            seen.add(prior)
            prior = indexed[prior].prerequisite
        probes = lesson.probes()
        item: dict[str, Any] = {
            "name": lesson.title,
            "body": lesson.excerpt,
            "source": lesson.source,
            "prior": lesson.prerequisite,
            "cards": {},
        }
        if lesson.lens:
            item.update(terms=lesson.lens.terms, pair=[lesson.lens.left, lesson.lens.right])
        for key, probe in probes.items():
            view, answer = probe.present(title + lesson.title + key, 0)
            item["cards"][key] = dict(view, answer=answer, why=probe.reason, trace=probe.trace)
        materials.append(item)
    # Build the same finite branching policy as the web tutor, offline and without a database.
    transitions: dict[str, list[list[str | int]]] = {}
    for key, history in (
        ("diagnose", []),
        ("foundation", [False]),
        ("stretch", [True]),
        ("recall", [True, True]),
        ("retry", [False, False, False]),
    ):
        transitions[key] = []
        for matched in (False, True):
            updated: list[bool | None] = [*history, matched]
            phase, due = progress(updated, 0)
            target = route(updated) if phase == "transfer" else phase
            transitions[key].append([target, due])
    result = {"schema": 1, "title": title, "lessons": materials, "steps": transitions}
    return {**result, "revision": hashlib.sha256(json.dumps(result).encode()).hexdigest()}


def render(data: dict[str, Any]) -> str:
    # Escape markup even in application/json. Course material only reaches textContent.
    template = Path(__file__).with_name("reader.html").read_text("utf8")
    return template.replace(
        "__COURSE_JSON__",
        json.dumps(data, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026"),
    )
