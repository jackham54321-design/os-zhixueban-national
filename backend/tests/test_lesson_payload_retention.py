import json

import pytest
from openpyxl import Workbook, load_workbook
from scripts.learning_product.audit_lesson_packages import audit
from scripts.learning_product.enhance_workbook import enhance


def _source(path):
    book = Workbook()
    sheet = book.active
    sheet.title = "教学内容块"
    sheet.append(
        [
            "内容块ID",
            "知识点ID",
            "块序",
            "块类型",
            "标题",
            "正文",
            "结构化载荷",
            "来源标识",
            "审核状态",
            "备注",
        ]
    )
    sheet.append(
        [
            "help",
            "point",
            1,
            "definition",
            "判断依据",
            "原创机制",
            None,
            "synthetic",
            "approved",
            None,
        ]
    )
    for order, role in enumerate(("concept", "transfer", "delayed_review"), 2):
        payload = {
            "kind": "checkpoint",
            "assessment_mode": "formative_not_graded",
            "practice_role": role,
            "prompt": "原创问题",
            "answer": "原创参考解释",
        }
        sheet.append(
            [
                f"check-{role}",
                "point",
                order,
                "example",
                role,
                None,
                json.dumps(payload),
                "synthetic",
                "approved",
                None,
            ]
        )
    book.save(path)


def test_only_explicit_manifest_allows_exact_checkpoint_overlay(tmp_path):
    source, candidate = tmp_path / "source.xlsx", tmp_path / "candidate.xlsx"
    manifest = tmp_path / "practice.json"
    _source(source)
    manifest.write_text(
        json.dumps(
            {
                "lessons": [
                    {
                        "knowledge_point_id": "point",
                        "existing_checkpoints": [
                            {
                                "index": 0,
                                "payload": {
                                    "options": {"A": "原因一", "B": "原因二"},
                                    "answer_key": "A",
                                    "remediation": "阅读判断依据",
                                },
                            }
                        ],
                    }
                ]
            }
        )
    )
    assert enhance(source, candidate, manifest)["updated_checkpoints"] == 1
    with pytest.raises(ValueError, match="payload changed"):
        audit(source, candidate)
    result = audit(source, candidate, practice_manifest_path=manifest)
    assert result["structural_check"] == "pass"
    assert result["practice_manifest_sha256"] is not None
    assert result["semantic_check"] == "pending"


def test_unapproved_nested_payload_edit_is_rejected_even_with_manifest(tmp_path):
    source, candidate = tmp_path / "source.xlsx", tmp_path / "candidate.xlsx"
    manifest = tmp_path / "practice.json"
    _source(source)
    manifest.write_text(json.dumps({"lessons": []}))
    enhance(source, candidate, manifest)
    book = load_workbook(candidate)
    cell = book["教学内容块"].cell(3, 7)
    payload = json.loads(cell.value)
    payload["steps"] = ["未经批准的答案过程"]
    cell.value = json.dumps(payload)
    book.save(candidate)
    with pytest.raises(ValueError, match="payload changed"):
        audit(source, candidate, practice_manifest_path=manifest)
