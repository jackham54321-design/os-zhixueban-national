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


@pytest.mark.parametrize("address", ["4099 B", "4099B", " 4099 bytes ", "4099 Byte", "4099"])
@pytest.mark.parametrize(("frame", "expected_step"), [("8", 3), ("9", 0)])
def test_byte_label_preserves_wrong_and_correct_student_work(address, frame, expected_step):
    from os_agent_system.modules.qa.worksheet import Worksheet, diagnose

    fields = dict(address=address, size="1", unit="KB", table="4:9", work=f"4 3 {frame} 9219")
    _, sheet = unpack_scan(json.dumps(dict(kind="paging", fields=fields)))
    assert isinstance(sheet, Worksheet)
    assert sheet.fields["address"] == "4099"
    assert sheet.fields["work"] == fields["work"]
    mismatch = diagnose(sheet)["mismatch"]
    assert (mismatch or {}).get("step", 0) == expected_step


@pytest.mark.parametrize("address", ["4099 KB", "4099 b", "4099 bits", "409? B", "4 099 B"])
def test_never_guess_address_or_drop_a_different_unit(address):
    from os_agent_system.modules.qa.worksheet import Worksheet, diagnose

    fields = dict(address=address, size="1", unit="KB", table="4:9", work="4 3 9 9219")
    sheet = Worksheet(kind="paging", fields=fields)
    assert sheet.fields["address"] == address
    with pytest.raises(ValueError):
        diagnose(sheet)


@pytest.mark.parametrize(("size", "unit"), [("1", "KB"), ("1", "kB"), ("1024", "B")])
@pytest.mark.parametrize(
    ("work", "step", "fragment"),
    [
        ("4 3 8 9219", 3, "与你写的 9219 B 不一致"),
        ("4 3 8 8195", 3, "物理地址一致，但页框选错了"),
        ("4 3 9 9219", 0, ""),
        ("4 0 8 9219", 2, "取余"),
    ],
)
def test_verify_student_arithmetic_in_bytes(size, unit, work, step, fragment):
    from os_agent_system.modules.qa.worksheet import Worksheet, diagnose

    fields = dict(address="4099 B", size=size, unit=unit, table="4:9", work=work)
    _, sheet = unpack_scan(json.dumps(dict(kind="paging", fields=fields)))
    assert isinstance(sheet, Worksheet)
    report = diagnose(sheet)
    assert sheet.fields["work"] == work
    assert report["trace"]["facts"]["page_size_bytes"] == 1024
    assert report["trace"]["facts"]["physical_address"] == 9219
    mismatch = report["mismatch"] or {}
    assert mismatch.get("step", 0) == step
    assert fragment in mismatch.get("hint", "")
    if step == 3:
        assert "8 × 1024 + 3 = 8195 B" in mismatch["hint"]  # noqa: RUF001
        assert "查一次页号 4" in mismatch["hint"]


@pytest.mark.parametrize(
    ("size", "unit"),
    [("1", "Kb"), ("1", "kb"), ("1024", "b"), ("1 KB", "B"), ("0", "B"), ("?", "KB")],
)
def test_reject_unclear_page_sizes(size, unit):
    from os_agent_system.modules.qa.worksheet import Worksheet, diagnose

    fields = dict(address="4099", size=size, unit=unit, table="4:9", work="4 3 9 9219")
    with pytest.raises(ValueError):
        diagnose(Worksheet(kind="paging", fields=fields))
