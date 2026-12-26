"""Real application, synthetic lessons, no provider traffic."""

# ruff: noqa: RUF001
from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from os_agent_system.course_kit.author import extract, load, save, sections, validate
from os_agent_system.course_kit.classroom import Changed, Classroom
from os_agent_system.course_kit.labs import LABS, adder, binary, container, graph, rr, stop_wait
from os_agent_system.course_kit.server import application

BASE = Path(__file__).resolve().parents[2] / "examples/transfer"
UNITS = load(BASE / "courses.json")
QUEUE, BFS, SEARCH, STACK, TOPO, RR, ARQ, CPU = [u.key for u in UNITS]


def test_import_and_review(tmp_path):
    rows = sections("数据结构", BASE / "数据结构.md")
    assert len(rows) == 5
    generated = UNITS[0].model_dump(exclude=set(rows[0]))

    def model(prompt):
        assert rows[0]["title"] in prompt
        return json.dumps(generated)

    assert extract(rows[0], [QUEUE], model) == UNITS[0]
    for bad in (
        {"lab": "eval"},
        {"body": "altered"},
        {"quote": "this is invented"},
        {"recall": generated["diagnose"]},
        {"stretch": ["x", "y", "y", "z"]},
    ):
        with pytest.raises(ValueError):
            extract(rows[0], [QUEUE], lambda _, item=bad: json.dumps({**generated, **item}))
    draft = tmp_path / "draft.json"
    save(draft, UNITS)
    with pytest.raises(ValueError):
        load(draft)
    saved = tmp_path / "ready.json"
    save(saved, UNITS, approved=True)
    assert load(saved) == UNITS
    saved.write_text(saved.read_text().replace("普通队列", "更改队列"))
    with pytest.raises(ValueError):
        load(saved)
    with pytest.raises(ValueError):
        validate([UNITS[1]])
    with pytest.raises(ValueError):
        validate([UNITS[0].model_copy(update={"requires": [BFS]}), UNITS[1]])


@pytest.mark.parametrize(
    ("ext", "member"), [("docx", "word/document.xml"), ("pptx", "ppt/slides/slide1.xml")]
)
def test_text_documents(tmp_path, ext, member):
    doc = tmp_path / ("队列." + ext)
    with ZipFile(doc, "x") as f:
        f.writestr(member, '<p xmlns="urn:word"><t>先进先出是普通队列的特点。</t></p>')
    assert sections("数据结构", doc)[0]["body"] == "先进先出是普通队列的特点。"


def test_all_registered_labs_and_failures():
    assert {u.lab for u in UNITS} == set(LABS)
    for lab in LABS.values():
        assert lab.run(lab.sample)
        with pytest.raises(ValueError):
            lab.run("")
    assert graph("AB AC BD CD")[3]["items"] == ["D"]
    assert graph("AB AC BD CD")[-1]["visited"] == list("ABCD")
    assert "环" in graph("AB BA", True)[-1]["note"]
    assert graph("AC BC CD", True)[-1]["visited"] == list("ABCD")
    assert rr("1 2 2 2")[2]["items"] == ["P1 · 1", "P2 · 1", "P3 · 1"]
    assert container("A B -")[-1]["items"] == ["B"]
    assert container("A B -", True)[-1]["items"] == ["A"]
    assert binary("9 2 6 9 13")[-1]["active"] == 2
    with pytest.raises(ValueError):
        binary("9 9 3")
    with pytest.raises(ValueError):
        rr("0 2")
    assert sum("交付 " in x["items"][-1] for x in stop_wait("3 2")) == 3
    for a in [0, 1, 127, 128, 173, 255]:
        for b in range(256):
            last = adder(f"{a} {b}")[-1]
            assert last["items"][-1] == f"R3={(a + b) % 256}"
            assert last["note"].endswith(str((a + b) // 256))


def test_cross_course_consent_and_state(tmp_path):
    db = tmp_path / "progress.db"
    room = Classroom(UNITS, db)
    q = room.view("one", QUEUE, False)["quiz"]
    assert "answer" not in q and "why" not in q
    with pytest.raises(Changed):
        room.answer("two", QUEUE, q["key"], 0, 5)
    room.answer("one", QUEUE, q["key"], q["choices"].index("甲"), 5)
    with pytest.raises(Changed):
        room.answer("one", QUEUE, q["key"], None, 5)
    assert room.view("one", RR, False)["advice"]["target"] == RR
    assert room.view("two", RR, True)["advice"]["target"] == RR
    assert room.view("one", RR, True)["advice"]["path"] == [RR, QUEUE]
    assert Classroom(UNITS[:6], db).view("one", QUEUE, False)["quiz"]["phase"] == "foundation"
    changed = UNITS[0].model_copy(update={"correction": "新版讲解"})
    assert not Classroom([changed], db).records("one")
    room = Classroom(UNITS, db)
    f = room.view("one", QUEUE, True)["quiz"]
    room.answer("one", QUEUE, f["key"], f["choices"].index("蓝"), 10)
    state = room.records("one")[QUEUE]
    assert "choices" not in room.quiz("one", QUEUE, state, 86409)
    recall = room.quiz("one", QUEUE, state, 86410)
    assert recall["question"] == UNITS[0].recall[0]
    assert room.advise(RR, room.records("one"), True, 86410)["target"] == QUEUE
    room.answer("one", QUEUE, recall["key"], None, 86410)
    assert room.records("one")[QUEUE]["phase"] == "retry"
    retry = room.records("one")[QUEUE]
    assert room.quiz("one", QUEUE, retry, 172809)["phase"] == "waiting"
    assert room.quiz("one", QUEUE, retry, 172810)["phase"] == "foundation"


def test_retrieval_scope_and_client_isolation(tmp_path):
    prompts = []

    def model(prompt):
        prompts.append(prompt)
        return json.dumps({"引文": UNITS[1].quote, "讲解": "按层访问", "追问": "队列如何变化？"})

    room = Classroom(UNITS, tmp_path / "state.db", model)
    app = application(room, b"unit-fixture")
    site = "http://127.0.0.1:4416"
    with TestClient(app, base_url=site) as c:

        def post(**kw):
            return c.post("/lesson", json=kw, headers={"Origin": site})

        assert post(action="open").status_code == 403
        assert c.get("/").status_code == 200
        assert c.post("/lesson", json={"action": "open"}).status_code == 403
        assert post(action="run", lesson=QUEUE, value="-").status_code == 422
        assert post(action="open", lesson="unknown").status_code == 404
        quiz = post(action="open", lesson=BFS).json()["quiz"]
        assert post(action="answer", lesson=BFS, ticket=quiz["key"], choice=2).status_code == 422
        choice = quiz["choices"].index(UNITS[1].diagnose[1])
        body = dict(action="answer", lesson=BFS, ticket=quiz["key"], choice=choice)
        assert post(**body).json()["quiz"]["phase"] == "stretch"
        assert post(**body).status_code == 409
        data = post(action="ask", lesson=BFS, value="演示 BFS【AB AC BD CD】").json()
        assert not prompts and len(data["frames"]) == 5
        assert (
            post(action="ask", lesson=BFS, value="BFS 为什么能按层访问", live=True).json()["mode"]
            == "AI 讲解"
        )
        assert len(prompts) == 1 and UNITS[1].recall[0] not in prompts[0]
        assert UNITS[5].body not in prompts[0]
        assert (
            post(action="ask", lesson=BFS, value="谈谈时间片轮转")
            .json()["lesson"]
            .startswith("数据结构")
        )
        assert (
            post(action="ask", lesson=BFS, value="二分查找", live=True).json()["mode"] != "AI 讲解"
        )
        c.cookies.clear()
        c.get("/")
        assert post(action="open", lesson=BFS).json()["quiz"]["phase"] == "diagnose"
