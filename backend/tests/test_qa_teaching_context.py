from __future__ import annotations

import json
from dataclasses import asdict

import pytest
from test_qa_evidence import _point_fixture

from os_agent_system.modules.learning.schemas import TeachingContentBlockRead
from os_agent_system.modules.qa.evidence import EvidenceBuildError
from os_agent_system.modules.qa.teaching_context import collect_teaching_context


def _block(source_id: str = "B1", **changes: object) -> TeachingContentBlockRead:
    return TeachingContentBlockRead.model_validate({
        "source_id": source_id, "block_order": 1, "block_type": "paragraph",
        "title": "新讲解", "text": "进程的资源与线程的执行现场需要区分。",
        "payload": None, "asset_source_id": None, "asset_url": None,
        "source_reference": "课程讲解第2章 · 新修订", **changes,
    })


def test_current_teaching_text_is_preserved_with_its_exact_source_and_version() -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [_block()]})
    context = collect_teaching_context(point)
    assert context.course_id == point.course_id
    assert context.content_version_id == point.content_version_id
    assert context.point_source_id == point.source_id
    assert context.excerpts[0].source_reference == "课程讲解第2章 · 新修订"
    assert context.excerpts[0].text == "进程的资源与线程的执行现场需要区分。"
    assert context.omitted_block_count == 0


@pytest.mark.parametrize("complete", [False, True])
def test_checkpoint_answers_stay_excluded_even_for_full_explanation(complete: bool) -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [
        _block(block_type="example", text="CHECKPOINT_BODY_SECRET", payload={
            "kind": "checkpoint", "answer": "ANSWER_SECRET", "reference_answer": "REFERENCE_SECRET",
            "explanation": "EXPLANATION_SECRET", "steps": ["STEP_SECRET"],
        }),
    ]})
    context = collect_teaching_context(point, include_worked_examples=complete)
    assert context.excerpts == ()
    assert context.resources == ()
    assert context.omitted_block_count == 1


def test_worked_example_requires_explicit_policy_and_preserves_table_positions() -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [
        _block(block_type="example", text="比较分配前后的资源。", payload={
            "input_table": {"headers": ["资源", "可用"], "rows": [["A", 2], [None, 3]]},
            "steps": ["比较请求与可用资源。"], "conclusion": "暂时等待。",
            "answer_key": "MUST_NOT_SERIALIZE", "html": "MUST_NOT_SERIALIZE",
        }),
    ]})
    assert collect_teaching_context(point).excerpts == ()
    full = collect_teaching_context(point, include_worked_examples=True)
    text = full.excerpts[0].text
    assert "资源 | 可用\nA | 2\n | 3" in text
    assert "比较请求与可用资源。\n暂时等待。" in text
    assert "MUST_NOT_SERIALIZE" not in text


def test_demo_descriptors_do_not_read_or_expose_urls_code_or_arbitrary_payload() -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [
        _block(block_type="example", payload={
            "kind": "banker_safety_demo", "html": "<script>SECRET_CODE</script>",
            "url": "file:///Users/example/private.html", "steps": ["SECRET_STEP"],
        }),
        _block("B2", block_type="image", asset_source_id="ASSET-1",
               asset_url="/api/v1/authorized-assets/ASSET-1", payload={"caption": "进程状态转换"}),
    ]})
    result = collect_teaching_context(point, include_worked_examples=True)
    assert [item.kind for item in result.resources] == ["interactive", "image"]
    assert result.resources[1].asset_source_id == "ASSET-1"
    rendered = json.dumps(asdict(result), ensure_ascii=False)
    assert "进程状态转换" in rendered
    assert "SECRET" not in rendered
    assert "file://" not in rendered
    assert "/api/" not in rendered


def test_lists_and_tables_extract_only_supported_visible_values() -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [
        _block("B1", block_type="bullet_list", text=None,
               payload={"items": ["就绪", {"answer": "SECRET"}, "运行", 12]}),
        _block("B2", block_type="table", text=None,
               payload={"headers": ["状态", "CPU"], "rows": [["运行", 1], ["就绪", 0]]}),
    ]})
    context = collect_teaching_context(point)
    assert context.excerpts[0].text == "就绪\n运行"
    assert context.excerpts[1].text == "状态 | CPU\n运行 | 1\n就绪 | 0"


def test_whole_block_budget_is_deterministic_and_reports_omission() -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [
        _block("B2", block_order=2, text="第二个完整解释。"),
        _block("B1", block_order=1, text="不能从中间截断的公式。"),
    ]})
    context = collect_teaching_context(point, max_blocks=1)
    assert [item.block_source_id for item in context.excerpts] == ["B1"]
    assert context.excerpts[0].text == "不能从中间截断的公式。"
    assert context.omitted_block_count == 1
    tiny = collect_teaching_context(point, max_characters=1)
    assert tiny.excerpts == ()
    assert tiny.omitted_block_count == 2


@pytest.mark.parametrize("field", ["text", "title", "source_reference"])
def test_local_file_paths_fail_closed(field: str) -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [
        _block(**{field: "/Users/example/private/course.pdf"}),
    ]})
    with pytest.raises(EvidenceBuildError, match="unsafe_source_reference"):
        collect_teaching_context(point)


def test_textbook_paths_are_omitted_without_weakening_file_checks() -> None:
    point = _point_fixture().model_copy(update={
        "source_id": "OS408-FS-KP-03",
        "teaching_blocks": [
            _block("B1", text="路径 /home/student/a.txt"),
            _block("B2", text="按目录逐级查找。"),
        ],
    })
    context = collect_teaching_context(point)
    assert context.omitted_block_count == 1
    assert [block.text for block in context.excerpts] == ["按目录逐级查找。"]
    with pytest.raises(EvidenceBuildError, match="unsafe_source_reference"):
        collect_teaching_context(point.model_copy(update={
            "teaching_blocks": [_block(text="/Users/private/notes.txt")],
        }))


def test_ambiguous_block_identity_is_rejected() -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [_block(), _block()]})
    with pytest.raises(EvidenceBuildError, match="duplicate_teaching_block"):
        collect_teaching_context(point)


def test_resources_without_text_still_count_toward_the_budget() -> None:
    point = _point_fixture().model_copy(update={"teaching_blocks": [
        _block(f"B{i}", text=None, payload={"kind": "banker_safety_demo"})
        for i in range(5)
    ]})
    result = collect_teaching_context(point, max_blocks=2)
    assert result.excerpts == ()
    assert len(result.resources) == 2
    assert result.omitted_block_count == 3


@pytest.mark.parametrize("limits", [{"max_blocks": 0}, {"max_characters": 16001}])
def test_caller_cannot_disable_or_expand_context_limits(limits: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="teaching_context_limit_invalid"):
        collect_teaching_context(_point_fixture(), **limits)
