import json

import pytest

from os_agent_system.modules.qa.worksheet import unpack_scan


@pytest.mark.parametrize(
    ("kind", "fields", "missing"),
    [
        ("cpu", {"algorithm": "SRTF", "jobs": "A:0 7;B:2 4"}, "work"),
        ("sync", {"initial": "1", "events": "A:P", "work": None}, "work"),
        (
            "disk",
            {"algorithm": "LOOK", "start": "20", "requests": "4 6", "work": "4 6"},
            "direction",
        ),
        ("banker", {"available": "1", "matrix": "P0:1/2"}, "work"),
        (
            "paging",
            {"address": "4", "size": "1", "unit": "", "table": "0:1", "work": "1 1"},
            "unit",
        ),
        ("replacement", {"algorithm": "LRU", "frames": "2", "refs": "1 2"}, "work"),
    ],
)
def test_keep_known_cells_without_inference(kind, fields, missing):
    body = json.dumps({"kind": kind, "fields": fields})
    for text in (body, "```json\n" + body + "\n```"):
        _, sheet = unpack_scan(text)
        assert sheet and sheet.fields == {**fields, missing: "?"}


def test_never_guess_or_extract_untrusted_output():
    good = '{"kind":"sync","fields":{"initial":"1","events":"A:P","work":"0"}}'
    for text in (
        good + good,
        "read this " + good,
        good + " trailing",
        good.replace('"1"', "1"),
        good.replace('"1"', '"1","initial":"0"'),
        good.replace('"1"', '"1","x":"2"'),
        good.replace('"1"', '"<script>"'),
        good.replace('"sync"', "[]"),
        '{"kind":"cpu","fields":{"algorithm":"SJF"}}',
        '{"kind":"disk","fields":{}}',
    ):
        assert unpack_scan(text)[1] is None
