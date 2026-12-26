from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from scripts.learning_product.editorial_workbook import build, validate_lessons

from os_agent_system.modules.content.validator import _reading_layer_findings


def authoring() -> dict:
    return {
        "schema_version": "editorial-two-layer-v1",
        "lessons": [
            {
                "point_id": "KP-1",
                "title": "操作系统在忙什么？",  # noqa: RUF001 - Chinese learner text
                "writer_reply_id": "writer-message",
                "brief": [{"type": "paragraph", "text": "管理资源，提供服务。"}],
                "detail": [{"type": "paragraph", "text": "保存视频时，应用请求操作系统服务。"}],
                "editor_notes": ["教材操作系统职责定义"],
                "shared_block_ids": [],
            }
        ],
    }


@pytest.mark.parametrize(
    "layers,valid",
    [
        ([None, None], True),
        (["brief", "detail", "shared"], True),
        (["brief", "shared"], False),
        (["brief", "detail", None], False),
        (["brief", "detail", "other"], False),
        (["brief", "detail", {}], False),
    ],
)
def test_import_requires_both_layers_only_for_revised_lessons(layers: list, valid: bool) -> None:
    rows = {
        "教学内容块": [
            {
                "_row": index + 2,
                "知识点ID": "KP-1",
                "结构化载荷": json.dumps({"reading_layer": layer} if layer is not None else {}),
            }
            for index, layer in enumerate(layers)
        ]
    }
    assert bool(_reading_layer_findings(rows)) is not valid


def test_new_authoring_does_not_require_warning_image_or_fixed_block_count() -> None:
    assert len(validate_lessons(authoring())) == 1
    missing = authoring()
    missing["lessons"][0]["detail"] = []
    with pytest.raises(ValueError, match="missing detail"):
        validate_lessons(missing)
    missing = authoring()
    missing["lessons"][0]["brief"] = [{"type": "heading"}]
    with pytest.raises(ValueError, match="missing explanation"):
        validate_lessons(missing)
    missing = authoring()
    missing["lessons"][0]["brief"] = [{"type": "paragraph", "text": ""}]
    with pytest.raises(ValueError, match="empty text"):
        validate_lessons(missing)


def test_candidate_preserves_questions_other_lessons_and_checkpoint_identity(
    tmp_path: Path,
) -> None:
    source, candidate, content = [
        tmp_path / name for name in ("source.xlsx", "candidate.xlsx", "authoring.json")
    ]
    book = Workbook()
    book.active.title = "知识点"
    book.active.append(["知识点ID", "知识点名称"])
    book.active.append(["KP-1", "旧标题"])
    book.active.append(["KP-2", "另一课"])
    blocks = book.create_sheet("教学内容块")
    blocks.append(
        [
            "内容块ID",
            "知识点ID",
            "块序",
            "块类型",
            "标题",
            "正文",
            "结构化载荷",
            "资产ID",
            "来源标识",
            "审核状态",
        ]
    )
    blocks.append(
        ["old-body", "KP-1", 1, "definition", None, "旧正文", None, None, "教材", "approved"]
    )
    blocks.append(
        [
            "checkpoint",
            "KP-1",
            2,
            "example",
            "重复标签",
            None,
            json.dumps(
                {
                    "kind": "checkpoint",
                    "prompt": "谁管理资源？",  # noqa: RUF001 - Chinese learner text
                    "answer_key": "A",
                    "remediation_block_source_id": "old-body",
                }
            ),
            None,
            "教材",
            "approved",
        ]
    )
    blocks.append(
        ["other", "KP-2", 1, "paragraph", None, "另一课正文", None, None, "教材", "approved"]
    )
    questions = book.create_sheet("题库")
    questions.append(["题目ID", "题干", "答案"])
    questions.append(["Q1", "正式题不改", "A"])
    book.save(source)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    data = authoring()
    data["lessons"][0]["checkpoint_updates"] = {"checkpoint": {"prompt": "本例怎样分工？"}}  # noqa: RUF001 - Chinese learner text
    data["lessons"][0]["interactive_demo"] = "supplemental_html_demo"
    data["lessons"][0]["diagram_writer_reply_id"] = "diagram-message"
    content.write_text(json.dumps(data, ensure_ascii=False))
    result = build(source, candidate, content, expected_source_sha256=digest)
    assert result["lessons"] == ["KP-1"]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    revised = load_workbook(candidate)
    rows = list(revised["教学内容块"].values)[1:]
    demo = json.loads(next(row for row in rows if row[0] == "ED-KP-1-demo")[6])
    assert demo["lesson_point_id"] == "KP-1"
    assert demo["writer_reply_id"] == "diagram-message"
    saved = next(row for row in rows if row[0] == "checkpoint")
    payload = json.loads(saved[6])
    assert payload["answer_key"] == "A"
    assert payload["prompt"] == "本例怎样分工？"  # noqa: RUF001 - Chinese learner text
    assert payload["reading_layer"] == "shared"
    assert payload["remediation_block_source_id"] == "ED-KP-1-brief-01"
    assert next(row for row in rows if row[0] == "other")[5] == "另一课正文"
    assert list(revised["题库"].values)[1] == ("Q1", "正式题不改", "A")
    with pytest.raises(ValueError, match="adopted source"):
        build(source, tmp_path / "bad.xlsx", content, expected_source_sha256="changed")
