import json

import pytest

from os_agent_system.course_kit.author import STAGES
from os_agent_system.course_kit.blueprint import planned
from os_agent_system.course_kit.library import assemble, read_material
from os_agent_system.course_kit.proof import calculate, check_options


@pytest.mark.parametrize(
    "expression", ["2**2", "2/0", "2+3", "5", "2//2", "f(2)", "9" * 100 + "+2"]
)
def test_constrained_arithmetic(expression):
    with pytest.raises(ValueError):
        calculate(expression, "Take 2")


def test_proved_values_not_just_formatting():
    assert check_options("0.6/2", "0.6 and 2", "0.3", "0.4")
    for a, b in [("0.3", "0.30"), ("0.4", "0.3"), ("0.3", "bad")]:
        with pytest.raises(ValueError):
            check_options("0.6/2", "0.6 and 2", a, b)


def test_planned_evidence_and_no_leak():
    files = [
        dict(
            read_material(f"{n}.txt", f"## Unit {n}\nThis is the body of lesson {n}.\n".encode()),
            kind="book",
        )
        for n in (1, 2)
    ]
    data = assemble("test", files, portable=True)

    def model(prompt):
        assert "body of lesson 2" not in prompt
        return json.dumps(
            dict(
                terms=["body"],
                prior=[],
                misconception="wrong",
                correction="right",
                **{
                    s: dict(
                        goal=s,
                        source=1 if s != "recall" else 999,
                        question=s + " split 6 into 2",
                        correct=3 if s != "diagnose" else 4,
                        wrong=1,
                        why="divide",
                        calc="6/2",
                    )
                    for s in STAGES
                },
            )
        )

    row = planned(data, 0, model)
    assert row["first"] == ["diagnose", "recall"]
    assert row["checks"]["recall"]["proof"] is None
    assert row["checks"]["foundation"]["calculation"] == "6/2 = 3"
    assert row["checks"]["foundation"]["proof"]["text"] in files[0]["pages"][0]
