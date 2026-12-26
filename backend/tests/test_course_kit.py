"""Course transfer and OS practice invariants. No external requests."""

# ruff: noqa: RUF001
import json
from dataclasses import replace
from pathlib import Path

import pytest
from test_study_tools_api import ROOT, record_counts
from test_study_tools_api import setup_agent as setup_agent

from os_agent_system.course_kit.mentor import draft, explain
from os_agent_system.course_kit.pack import Lesson, compile_pack, read_notes, render
from os_agent_system.modules.qa import tutor_practice as practice
from os_agent_system.modules.qa.course_agent_context import AgentContext
from os_agent_system.modules.qa.course_agent_contract import AgentAsk, AgentPage
from os_agent_system.modules.qa.lesson_checks import catalog
from os_agent_system.modules.qa.tutor_lenses import lenses, stretch
from os_agent_system.modules.qa.tutor_reasoning import contrast, teaching_cases

NOTES = Path(__file__).resolve().parents[2] / "examples/data-structures.md"


def test_all_anchors_branch_and_hold_back_recall():
    assert len(catalog()["anchors"]) == 145
    assert len(lenses()) == 74
    for point, code in catalog()["anchors"].items():
        scenarios = {}
        expected = practice.challenge(code, 0, "seed")[1]
        for choice in (expected, 1 - expected, None):
            state, result = practice.advance(point, {}, 0, "seed", choice)
            assert result["next"] == practice.project(point, state, 0, "seed")
            question = result["next"]["question"]
            assert ("contrast" in result) == (choice != expected)
            scenarios[choice] = question
            assert practice.cases()[code][1][0] not in str(result)
            _, correct, _, _ = practice._selected(code, state["outcomes"], "seed")
            state, result = practice.advance(point, state, 1, "seed", correct)
            assert result["matched"] and "key" not in result["next"]
            assert practice.cases()[code][1][0] not in str(result)
            assert practice.project(point, state, 86400, "seed")["phase"] == "waiting"
            assert (
                practice.project(point, state, 86401, "seed")["question"]
                == practice.cases()[code][1][0]
            )
        assert scenarios[expected] != scenarios[None] == scenarios[1 - expected]


def test_inflight_review_keeps_the_original_lesson():
    point = "essential:file-basics"
    old = {"point": point, "phase": "recall", "outcomes": [True, True], "due": 800}
    assert practice.project(point, old, 801, "s")["concept"] == "文件操作"
    track, _ = practice.advance(point, old, 801, "s", None)
    assert practice.project(point, track, 90000, "s")["concept"] == "文件操作"
    assert practice.project(point, {}, 801, "s")["concept"] == "文件分配表"


def test_salted_variants():
    varied = set()
    for code in lenses():
        items = [stretch(code, str(i)) for i in range(24)]
        if len(set(items)) > 1:
            varied.add(code)
            assert all(item.trace for item in items)
        for i, item in enumerate(items):
            assert item == stretch(code, str(i))
            view, index = item.present(str(i), 1)
            assert view["choices"][index] == item.answer != item.alternative
    assert len(varied) == 13


def test_comparison_must_come_from_this_lesson():
    for code, rule in catalog()["rules"].items():
        query = rule["concept"]
        assert [r.anchor for r in teaching_cases(query)] == [code]
        key = next(k for k, v in catalog()["anchors"].items() if v == code)
        req = AgentAsk(page=AgentPage(course_id="demo"), message=query + "怎么区分？")
        url = "/learn/points/" + key
        ctx = AgentContext()
        ctx.resource(query, url)
        ctx.add("实验", query + "的判断条件", "例", "/learn/points/KP-99-999", "v")
        assert not contrast(req, ctx, False, None)
        ctx.add("实验", query + "的判断条件", "例", url, "v")
        result = contrast(req, ctx, False, None)
        assert result["evidence_ids"] == ["E002"]
        assert not contrast(req, ctx, True, None)
        ctx.heading_evidence_ids.add("E002")
        assert not contrast(req, ctx, False, None)
    assert len(teaching_cases("广义的硬链接和双缓冲有什么区别")) > 1


def test_web_policy_grades_the_displayed_variant(setup_agent, client, database, monkeypatch):
    service, actor, page, gateway = setup_agent
    before = record_counts(database)
    monkeypatch.setitem(catalog()["anchors"], page.point_source_id, "03-003")

    def submit(view, choice):
        return client.post(
            ROOT + "/memories/practice",
            json={
                "page": page.model_dump(),
                "key": view["key"],
                "choice": choice,
                "remember": True,
            },
        )

    start = service.policy(actor, page)["practice"]
    correct = 0 if catalog()["rules"]["03-003"]["correct"] else 1
    plan = submit(start, correct).json()["next"]
    assert plan["level"] == "stretch"
    assert submit(start, correct).status_code == 409
    assert service.policy(actor, page)["practice"] == plan
    end = int(plan["question"].split("，")[2].split(" ")[0])
    response = submit(plan, plan["choices"].index(str(end - 7))).json()
    assert response["matched"] and response["trace"]
    assert response["next"]["phase"] == "waiting"
    assert record_counts(database)[:3] == before[:3] and not gateway.requests


def test_markdown_and_no_active_markup(tmp_path):
    title, lessons = read_notes(NOTES)
    pack = compile_pack(title, lessons)
    assert [len(x["cards"]) for x in pack["lessons"]] == [4, 4, 4, 0]
    assert pack["steps"]["diagnose"] == [["foundation", 0], ["stretch", 0]]
    assert pack["steps"]["recall"] == [["retry", 86400], ["done", 0]]
    assert pack["revision"] == compile_pack(title, lessons)["revision"]
    with pytest.raises(ValueError):
        compile_pack(title, [lessons[1]])
    with pytest.raises(ValueError):
        compile_pack(title, [replace(lessons[0], prerequisite=lessons[1].title), lessons[1]])
    with pytest.raises(ValueError):
        compile_pack(title, [replace(lessons[0], recall=lessons[0].diagnosis)])
    path = tmp_path / "lecture.md"
    path.write_text("# A\n## B\n</script><script>alert(1)</script>\n```py\n## code\n```")
    title, lessons = read_notes(path)
    assert len(lessons) == 1
    assert "</script><script>alert" not in render(compile_pack(title, lessons))
    path.write_text("## X\n说明\n```tutor\n关键词=X\n```")
    with pytest.raises(ValueError):
        read_notes(path)


def test_model_only_sees_selected_excerpt_and_cannot_approve():
    _, lessons = read_notes(NOTES)
    lesson = lessons[1]

    def generate(prompt):
        assert lesson.recall.question not in prompt
        assert lessons[0].excerpt not in prompt
        return json.dumps(
            {"引文": lesson.excerpt[:14], "讲解": "队列按层推进。", "追问": "还有什么条件？"}
        )

    assert explain(lesson, "BFS", generate).source == lesson.source
    with pytest.raises(ValueError, match="独立核算"):
        explain(lesson, "BFS", generate, verify=lambda answer: False)
    with pytest.raises(ValueError):
        explain(lesson, "BFS", lambda prompt: "{}")
    with pytest.raises(ValueError, match="未在本节"):
        explain(
            lesson,
            "BFS",
            lambda p: json.dumps({"讲解": "错误", "追问": "？", "引文": "完全虚构的讲义引文"}),
        )
    raw = Lesson(lesson.title, lesson.excerpt, lesson.source)
    sample = {"引文": lesson.excerpt[:14], "关键词": "普通队列", "对照甲": "甲", "对照乙": "乙"}
    for stage in ("诊断", "基础", "进阶", "隔日"):
        sample[stage] = [stage + part for part in ("题干", "正确项", "干扰项", "解释")]
    quote, fields = draft(raw, lambda p: json.dumps(sample))
    assert quote in raw.excerpt and len(fields.splitlines()) == 6 and not raw.probes()
    sample["隔日"] = sample["进阶"]
    with pytest.raises(ValueError):
        draft(raw, lambda p: json.dumps(sample))
