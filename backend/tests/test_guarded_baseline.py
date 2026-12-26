"""The baseline is a hard invariant even when the experimental reviewer fails."""

import json

import pytest
from sqlalchemy import select

from os_agent_system.course_kit.author import STAGES
from os_agent_system.course_kit.guarded import enhance, signals
from os_agent_system.course_kit.host import install
from os_agent_system.course_kit.library import assemble, read_material
from os_agent_system.course_kit.portable import compose
from os_agent_system.modules.content.models import Enrollment, Role, UserRole


def draft(_):
    return json.dumps(
        dict(
            terms=["sample"],
            evidence=1,
            prior=[],
            misconception="wrong",
            correction="right",
            **{
                s: dict(question=f"question {s}", correct="yes", wrong="no", why="original")
                for s in STAGES
            },
        )
    )


def fixture():
    data = assemble(
        "t",
        [
            dict(
                read_material("x.txt", b"The sample passage has an explicit condition."),
                kind="book",
            )
        ],
        True,
    )
    return data, compose(data["cards"], 0, draft)


def criticize(_):
    return json.dumps(
        {
            s: dict(
                goal="sample",
                source=1,
                code="key" if s == "stretch" else "ok",
                reason="invalid",
                fix=["new question", "no", "yes", "corrected"],
            )
            for s in STAGES
        }
    )


def confirm(prompt):
    obj = json.loads(prompt.split("\n", 1)[1])
    assert set(obj["items"]) == {"stretch"}
    return json.dumps(
        {
            "stretch": dict(
                same=True,
                why="changed only key",
                **{
                    k: "valid" if row[0] == "new question" else "wrong"
                    for k, row in obj["items"]["stretch"].items()
                },
            )
        }
    )


def test_only_concurred_changes():
    data, unit = fixture()
    before = unit.model_dump()
    report = enhance(data, 0, unit, criticize, confirm)
    assert report["changed"] == ["stretch"] and report["unit"].stretch[1] == "no"
    assert unit.model_dump() == before
    assert all(getattr(report["unit"], s) == getattr(unit, s) for s in STAGES if s != "stretch")


@pytest.mark.parametrize(
    "failure", ["", "{}", "[]", '{"stretch":"wrong"}', '{"stretch":{"same":"true"}}']
)
def test_keep_original_on_bad_report(failure):
    data, unit = fixture()
    for c, v in ((lambda _: failure, confirm), (criticize, lambda _: failure)):
        assert enhance(data, 0, unit, c, v)["unit"] == unit


def test_timeout_and_local_conflict():
    data, unit = fixture()

    def timeout(_):
        raise TimeoutError

    for c, v in [(timeout, confirm), (criticize, timeout)]:
        result = enhance(data, 0, unit, c, v)
        assert not result["changed"] and result["status"] != "complete"
    assert not signals(["a", "yes", "no", "根据材料 2"])
    assert signals(["a", "3+4=9", "8", "incorrect"])


def test_teacher_only_replay_and_revocation(client, database, seeded_ids, tmp_path):
    install(client.app, tmp_path / "guard")
    state = client.app.state
    scope = seeded_ids["course_id"]
    base = "/api/v1/course-library/" + scope
    assert (
        client.post(
            base + "/standard-draft", json={"action": "generate", "revision": "a" * 64}
        ).status_code
        == 403
    )
    with database.session_factory.begin() as db:
        uid = db.scalar(select(Enrollment.user_id))
        role = Role(code="teacher", name="test")
        db.add(role)
        db.flush()
        db.add(UserRole(user_id=uid, role_id=role.id, scope_type="course", scope_id=scope))
    ref = client.post(
        base + "/file?name=book.txt", content=b"The sample passage has an explicit condition."
    ).json()
    rev = client.post(
        base + "/draft",
        json=dict(name="x", portable=True, files=[dict(sha=ref["sha"], kind="book")]),
    ).json()["revision"]
    task = dict(revision=rev, action="generate", approved_material=True)
    state.library_author = draft
    state.library_critic = criticize

    def post(path, **kw):
        return client.post(base + path, json={**task, **kw})

    assert post("/standard-draft").status_code == 403
    state.library_model_sources = {ref["sha"]}
    assert post("/standard-draft", approved_material=False).status_code == 403
    a = post("/standard-draft").json()
    ticket = a["ticket"]
    assert post("/check-standard", ticket=ticket, index=1).status_code == 409
    assert post("/check-standard", ticket=ticket, cross_check=True).status_code == 409
    assert post("/check-standard", ticket=ticket, approved_material=False).status_code == 403
    state.library_model_sources = set()
    assert post("/check-standard", ticket=ticket).status_code == 403
    state.library_model_sources = {ref["sha"]}
    ticket = post("/standard-draft").json()["ticket"]
    state.library_author = confirm
    assert post("/check-standard", ticket=ticket).json()["changed"] == ["stretch"]
    assert post("/check-standard", ticket=ticket).status_code == 409
    assert client.get(base + "/courses").json() == []


def test_optional_screen_is_additive_and_fails_closed():
    from os_agent_system.course_kit.screening import cross_check

    data, unit = fixture()
    before = enhance(data, 0, unit, criticize, confirm)
    after = cross_check(
        before,
        lambda _: json.dumps(
            dict(zip(("1", "2", "3", "4"), ["specific conflict", "OK", "OK", "OK"], strict=True))
        ),
    )
    assert after["unit"] is before["unit"]
    assert after["checks"]["diagnose"]["priority"]
    assert not before["checks"]["diagnose"]["priority"]
    assert after["checks"]["stretch"]["priority"]
    assert cross_check(before, lambda _: "{}")["status"] == "partial"
    partial = {**before, "status": "partial"}
    assert cross_check(partial, lambda _: pytest.fail("no dispatch after failure")) is partial
