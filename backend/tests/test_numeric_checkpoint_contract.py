import json
from copy import deepcopy

import pytest

from os_agent_system.modules.content.checkpoint_contract import numeric_checkpoint_definition
from os_agent_system.modules.content.validator import _formative_checkpoint_findings


def definition():
    return {"response_format":"numeric_fields", "prompt":"A finite synthetic arithmetic task",
        "kind":"checkpoint", "assessment_mode":"formative_not_graded",
        "fields":[{"id":"page", "label":"Page"},
                  {"id":"starts", "label":"Starts", "kind":"integer_list", "length":2}],
        "answer_values":{"page":0, "starts":[5120,2048]},
        "problem_identity":{"kind":"paging","physical_memory_bytes":16384,
            "frame_count":16,"logical_bytes":2048,"address":500,
            "page_table":[{"page":0,"frame":5},{"page":1,"frame":2}]}}


def test_definition_identity_survives_copy_edits_but_not_a_different_problem():
    original=definition()
    changed=deepcopy(original)
    changed["prompt"]="A clearer wording of the same task"
    changed["fields"].reverse()
    changed["fields"][0]["label"]="Physical starts"
    original_fingerprint = numeric_checkpoint_definition(original).fingerprint()
    assert original_fingerprint == numeric_checkpoint_definition(changed).fingerprint()
    # Presentation field aliases must not turn the same givens into a new task.
    changed["fields"][1]["id"]="logical_page"
    changed["answer_values"]["logical_page"]=changed["answer_values"].pop("page")
    assert original_fingerprint == numeric_checkpoint_definition(changed).fingerprint()
    # Different memory/frame givens can produce the same answer vector.
    changed["problem_identity"]["physical_memory_bytes"]*=2
    changed["problem_identity"]["frame_count"]*=2
    assert original_fingerprint != numeric_checkpoint_definition(changed).fingerprint()


@pytest.mark.parametrize("change", ["expression","duplicate","ambiguous","boolean","fingerprint"])
def test_import_validation_rejects_unverified_numeric_keys(change):
    data=definition()
    if change=="expression":
        data["answer_values"]["page"]="1+2"
    if change=="duplicate":
        data["fields"][1]["id"]="page"
    if change=="ambiguous":
        data["options"]=["A","B"]
    if change=="boolean":
        data["answer_values"]["page"]=False
    if change=="fingerprint":
        data["question_fingerprint"]="a"*64
    findings=_formative_checkpoint_findings({"教学内容块":[
        {"_row":7,"内容块ID":"numeric","结构化载荷":json.dumps(data)},
    ]})
    assert [item.code for item in findings]==["formative_checkpoint_numeric_invalid"]


def test_response_parser_accepts_school_notation_without_executing_expressions():
    checked=numeric_checkpoint_definition(definition())
    for raw in ("5120 2048","5120，2048","[5120, 2048]"):
        assert checked.parse_response(json.dumps({"page":"0","starts":raw})) == {
            "page":0,"starts":[5120,2048],
        }
    for text in ('{"page":0,"page":1,"starts":[5120,2048]}',
                 '{"page":"1+2","starts":[5120,2048]}', "["*1200+"0"+"]"*1200):
        with pytest.raises(ValueError):
            checked.parse_response(text)
