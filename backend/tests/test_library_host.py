"""Isolated integration checks with real OS authorization dependencies."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from os_agent_system.course_kit.author import load
from os_agent_system.course_kit.host import install
from os_agent_system.course_kit.library import Library, admitted, read_material, search, teach
from os_agent_system.modules.content.models import Enrollment, Role, UserRole

EXAMPLE = Path(__file__).resolve().parents[2] / "examples/transfer/courses.json"


@pytest.mark.parametrize("allow_experiment", [True, False])
def test_teacher_gate_snapshot_and_original_enrollment(
    client, database, seeded_ids, tmp_path, allow_experiment
):
    install(client.app, tmp_path / "library")
    scope = seeded_ids["course_id"]
    base = "/api/v1/course-library/" + scope
    assert client.get(base + "/courses").json() == []
    unit = load(EXAMPLE)[0]
    content = ("## " + unit.title + "\n" + unit.body).encode()
    path = base + "/file?name=lecture.md"
    assert client.post(path, content=content).status_code == 403
    with database.session_factory.begin() as db:
        uid = db.scalar(select(Enrollment.user_id))
        role = Role(code="teacher", name="课堂测试")
        db.add(role)
        db.flush()
        db.add(UserRole(user_id=uid, role_id=role.id, scope_type="course", scope_id=scope))
    assert client.post(path.replace(scope, "other"), content=content).status_code == 403
    ref = client.post(path, content=content).json()
    data = client.post(
        base + "/draft", json={"name": "数据结构", "files": [{"sha": ref["sha"], "kind": "book"}]}
    ).json()
    assert client.get(base + "/courses").json() == []
    item = data["cards"][0]["unit"]
    calls = []
    client.app.state.library_author = calls.append
    generate = {"revision": data["revision"], "action": "generate", "approved_material": True}
    assert client.post(base + "/generate", json=generate).status_code == 403
    client.app.state.library_model_sources = {ref["sha"]}
    assert client.post(base + "/verify", json=generate).status_code == 403
    slides = client.post(
        base + "/file?name=01-slides.txt", content=b"Unapproved supplemental lecture slides."
    ).json()
    req_files = [{"sha": ref["sha"], "kind": "book"}, {"sha": slides["sha"], "kind": "slides"}]
    draft = client.post(
        base + "/draft", json={"name": "demo", "portable": True, "files": req_files}
    ).json()
    assert draft["generate"] and not draft["verify"]
    task = {**generate, "revision": draft["revision"]}
    assert client.post(base + "/verify", json=task).status_code == 403
    client.app.state.library_model_sources.add(slides["sha"])
    task["approved_material"] = False
    assert client.post(base + "/verify", json=task).status_code == 403
    task["approved_material"] = True
    assert client.post(base.replace(scope, "other") + "/verify", json=task).status_code == 403
    generate["approved_material"] = False
    assert client.post(base + "/generate", json=generate).status_code == 403
    assert not calls
    updated = {
        **unit.model_dump(),
        "title": item["title"],
        "source": item["source"],
        "body": item["body"],
        "contrast": {
            "concept": "test",
            "rule": "check",
            "cases": [["one", "left"], ["two", "right"]],
        },
    }
    req = {"revision": data["revision"], "units": [updated]}
    assert client.post(base + "/approve", json=req).status_code == 422
    req["checked"] = [0]
    req["experiments"] = [-1]
    assert client.post(base + "/approve", json=req).status_code == 422
    req.pop("experiments")
    if allow_experiment:
        req["experiments"] = [0]
    rev = client.post(base + "/approve", json=req).json()["revision"]
    assert client.post(base + "/approve", json=req).status_code == 422

    def task(**kw):
        return client.post(base + "/lesson", json={"revision": rev, "action": "open", **kw})

    assert task(revision=data["revision"]).status_code == 422
    start = task().json()["view"]["quiz"]
    assert "answer" not in start
    assert task(action="read", file=ref["sha"], page=1).status_code == 403
    assert task(action="image", file=ref["sha"], page=1).status_code == 403
    result = task(action="answer", ticket=start["key"], choice=None)
    assert bool(result.json()["feedback"]["experiment"]) is allow_experiment
    assert bool(task().json()["view"]["experiment"]) is allow_experiment
    assert result.json()["view"]["quiz"]["phase"] == "foundation"
    assert task(action="answer", ticket=start["key"], choice=None).status_code == 409
    with database.session_factory.begin() as db:
        db.scalar(select(Enrollment)).status = "inactive"
    assert task().status_code == 403


def test_library_scope(tmp_path):
    lib = Library(tmp_path)
    raw = read_material("a.txt", b"Queue permits first in first out")
    lib.put("scope", "alice", raw)
    refs = [{"sha": raw["sha"], "kind": "book"}]
    with pytest.raises(ValueError):
        lib.draft("other", "alice", "ds", refs)
    with pytest.raises(ValueError):
        lib.draft("scope", "bob", "ds", refs)
    data = lib.draft("scope", "alice", "ds", refs)
    rev = lib.store("scope", "alice", data)
    with pytest.raises(ValueError):
        lib.get("scope", rev, "bob")
    with pytest.raises(ValueError):
        lib.get("scope", rev)
    assert lib.get("scope", rev, "alice")["name"] == "ds"
    card = data["cards"][0]
    slide = dict(raw, kind="slides", sha="other")
    assert not admitted(card, slide, 0)
    supplement = dict(raw, kind="exercises", sha="problems")
    assert not admitted(card, supplement, 0)
    card["supplements"] = {"problems": 1}
    assert admitted(card, supplement, 0)
    assert not admitted(card, supplement, 1)
    data["files"].append(slide)
    assert all(x["kind"] == "book" for x in search(data, 0, "Queue"))


def test_citations_and_fail_closed():
    hits = [
        dict(text="FIFO handles the oldest item in this particular example.", kind="book", page=2)
    ]
    for value in [0, -1, 2, False, None]:
        with pytest.raises(ValueError):
            teach(hits, "FIFO", lambda _, v=value: json.dumps(dict(id=v, answer="ok", next="test")))
    res = teach(hits, "FIFO", lambda _: json.dumps(dict(id=1, answer="ok", next="test")))
    assert res["quote"] in hits[0]["text"]
