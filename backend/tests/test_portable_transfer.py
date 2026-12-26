"""Generic fixtures only. No teaching material, course names or providers."""

import json

import pytest

from os_agent_system.course_kit.author import STAGES, validate
from os_agent_system.course_kit.library import admitted, assemble, read_material
from os_agent_system.course_kit.portable import compose, excerpts


def test_evidence_belongs_to_its_source_and_spans_whole_file():
    rows = [f"Source paragraph number {i} for the test." for i in range(300)]
    spans = excerpts(rows)
    assert spans[0] == rows[0] and spans[-1] == rows[-1] and len(spans) > 3
    assert set(spans) <= set(rows) and len("\n\n".join(spans)) <= 5900


def test_generic_scope_no_prebuilt_content_or_future_edges():
    files = [
        dict(
            read_material(
                f"private-{i}.txt", f"Lesson {i}\nThis is a long sample text with ID {i}.".encode()
            ),
            kind="book",
        )
        for i in range(2)
    ]
    cards = assemble("demo", files, portable=True)["cards"]
    assert all(not c["unit"]["diagnose"][0] and c["portable"] for c in cards)
    assert not admitted(cards[0], files[1], 0)

    def model(prompt):
        assert "private-" not in prompt
        return json.dumps(
            dict(
                evidence=1,
                prior=[],
                terms=["sample"],
                misconception="bad",
                correction="good",
                **{k: dict(question=k, correct="1", wrong="2", why="3") for k in STAGES},
            )
        )

    a = compose(cards, 0, model)

    def reply(**update):
        return lambda p: json.dumps({**json.loads(model(p)), **update})

    b = compose(cards, 1, reply(prior=[1]))
    bilingual = compose(
        cards,
        1,
        reply(terms=[{"original": "sample", "translation": "示例"}, ["ID", "编号"]], evidence=[1]),
    )
    assert bilingual.terms == ["sample", "示例", "ID", "编号"]
    assert b.requires == [a.key] and len(validate([a, b])) == 2 and b.lab == "none"
    assert not compose(cards, 1, reply(prior=[2, 3], evidence=[1])).requires
    for invalid in [
        dict(evidence=0),
        dict(evidence=[1, 999]),
        dict(prior="ambiguous"),
        dict(lab="custom"),
        dict(recall=["x", "x", "x", "x"]),
    ]:
        with pytest.raises(ValueError):
            compose(cards, 1, reply(**invalid))
