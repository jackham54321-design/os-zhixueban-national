"""Build a local HTML tutor from Markdown, or preview the installed OS adapter."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT / "backend/src"))

from os_agent_system.course_kit import Probe
from os_agent_system.course_kit.pack import Lesson, compile_pack, read_notes, render


def operating_systems() -> tuple[str, list[Lesson]]:
    from os_agent_system.modules.qa.lesson_checks import catalog
    from os_agent_system.modules.qa.tutor_lenses import lenses, stretch
    from os_agent_system.modules.qa.tutor_practice import challenge

    def case(code: str, step: int) -> Probe:
        quiz, index, why, trace = challenge(code, step, "offline")
        return Probe(
            quiz["question"], quiz["choices"][index], quiz["choices"][1 - index], why, tuple(trace)
        )

    lessons = []
    for code, rule in catalog()["rules"].items():
        lens = replace(lenses()[code], stretch=stretch(code, "offline"))
        lessons.append(
            Lesson(
                rule["concept"],
                "\n".join([rule["reason"], lens.left, lens.right]),
                f"操作系统 · 概念卡 {code}",
                lens,
                case(code, 0),
                case(code, 1),
                case(code, 2),
            )
        )
    return "OS智学伴 · 操作系统", lessons


def main() -> None:
    parser = argparse.ArgumentParser(description="从讲义生成离线课程练习")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--notes", type=Path)
    source.add_argument("--os", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.suffix.lower() != ".html":
        parser.error("请用新的 .html 文件名")
    try:
        title, lessons = operating_systems() if args.os else read_notes(args.notes)
        pack = compile_pack(title, lessons)
        html = render(pack)
        with args.out.open("x", encoding="utf8") as output:
            output.write(html)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    deep = sum(bool(x.lens) for x in lessons)
    print(f"{title} · 共 {len(lessons)} 节，分支练习 {deep} 节，自主回忆 {len(lessons) - deep} 节")
    print(args.out.resolve().as_uri())


if __name__ == "__main__":
    main()
