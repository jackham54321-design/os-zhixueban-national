import json

import pytest

from os_agent_system.course_kit.author import STAGES
from os_agent_system.course_kit.checks import arithmetic_warning, warnings
from os_agent_system.course_kit.library import assemble, read_material
from os_agent_system.course_kit.verification import verified


def test_no_eval_and_no_blind_acceptance_of_wrong_equalities():
    assert arithmetic_warning("总数为 8 + 3(0.5) + 1.25 = 9.13")
    assert arithmetic_warning("两件共 4 \u00d7 2 = 7")
    assert arithmetic_warning("4/0=2")
    assert not arithmetic_warning("1/3=0.33")
    assert not arithmetic_warning("3+2*4=11")
    assert not arithmetic_warning("x+2=3")
    assert warnings(("参见材料 3", "对", "错", "例子"))


def fixture():
    return assemble(
        "test",
        [
            dict(
                read_material(f"01-{kind}.txt", ("A long sample sentence about " + kind).encode()),
                kind=kind,
            )
            for kind in ["book", "slides", "exercises"]
        ],
        portable=True,
    )


@pytest.mark.parametrize("repaired", [True, False])
def test_independent_choices_bound_revision(repaired):
    seen = []

    def call(prompt):
        seen.append(prompt)
        obj = json.loads(prompt.split("\n", 1)[1])
        if "questions" in obj:
            assert "SECRET" not in prompt
            result = {}
            for stage, (_, a, _) in obj["questions"].items():
                result[stage] = dict(pick="A" if a == "yes" else "B", id=1, note="source")
            if len(seen) == 2 or not repaired:
                result["stretch"]["id"] = 3  # exercise alone cannot prove it
            return json.dumps(result)
        assert "slides" in prompt and "exercises" in prompt
        return json.dumps(
            dict(
                quote_id=1,
                terms=["sample"],
                prior=[],
                misconception="wrong",
                correction="SECRET",
                contrast=dict(concept="term", rule="SECRET", cases=[["x", "a"], ["y", "b"]]),
                **{s: [s, "yes", "no", "SECRET"] for s in STAGES},
            )
        )

    result = verified(fixture(), 0, call)
    assert len(seen) == 4 and result["first"] == ["stretch"]
    assert result["adopted"] is repaired
    assert result["checks"]["stretch"]["agree"] is repaired


def test_no_guess_on_empty_model():
    with pytest.raises(ValueError):
        verified(fixture(), 0, lambda p: "{}")


def test_audit_preserves_baseline_and_separates_verification():
    calls = []

    def model(prompt):
        calls.append(prompt)
        if len(calls) == 1:
            return json.dumps(
                dict(
                    evidence=1,
                    terms=["sample"],
                    prior=[],
                    misconception="false",
                    correction="true",
                    **{
                        s: dict(question=s, correct="right", wrong="wrong", why="EXPLANATION")
                        for s in STAGES
                    },
                )
            )
        if len(calls) == 2:
            assert "EXPLANATION" not in prompt
            return "{}"
        return json.dumps(dict.fromkeys((*STAGES, "correction"), "OK"))

    result = verified(fixture(), 0, model, preserve=True, inspect=True)
    assert len(calls) == 3
    assert not result["adopted"] and not result["objections"]
    assert result["unit"].diagnose[3] == "EXPLANATION"
    assert not any(v["agree"] for v in result["checks"].values())


def test_split_scope_and_appendix():
    from os_agent_system.course_kit.verification import collect

    source = (
        "Contents\fChapter 1\nFirst\nOnly our first lecture should see alpha."
        "\fChapter 2\nSecond\nOnly our second lecture should see beta."
        "\fAppendix A\nHidden material must not become a lesson."
    )
    f = dict(read_material("example.txt", source.encode()), kind="book")
    data = assemble("test", [f], portable=True, split=True)
    assert [(c["start"], c["end"]) for c in data["cards"]] == [(1, 2), (2, 3)]
    selection = json.dumps(collect(data, 1))
    assert "beta" in selection and "alpha" not in selection and "Hidden" not in selection
    f["pages"][2] = "Chapter 4\nSomething that cannot be guessed"
    with pytest.raises(ValueError):
        assemble("test", [f], portable=True, split=True)
