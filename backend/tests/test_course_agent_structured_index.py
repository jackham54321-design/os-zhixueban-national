from __future__ import annotations

from sqlalchemy import select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    KnowledgePoint,
    TeachingContentBlock,
)
from os_agent_system.modules.qa.course_agent_context import (
    course_search_candidates,
    school_search_candidates,
    static_lessons,
)
from os_agent_system.modules.qa.course_agent_retrieval import BM25Index


def test_scoped_index_includes_visible_lists_tables_and_excludes_assessment_answers(
    database: Database, seeded_ids: dict[str, str]
) -> None:
    with database.session_factory.begin() as db:
        point = db.scalar(select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001"))
        for order, kind, payload in (
            (1, "bullet_list", {"items": ["seek synthetic term"]}),
            (2, "table", {"headers": ["fault"], "rows": [["protection fault"]]}),
            (3, "example", {"kind": "checkpoint", "answer": "HIDDEN_SECRET_SENTINEL"}),
        ):
            db.add(
                TeachingContentBlock(
                    content_version_id=point.content_version_id,
                    knowledge_point_id=point.id,
                    source_id=f"TB-INDEX-{order}",
                    block_order=order,
                    block_type=kind,
                    title="fixture",
                    payload=payload,
                    source_reference="fixture",
                    review_status="approved",
                )
            )
    with database.session_factory() as db:
        version = db.get(ContentVersion, seeded_ids["content_version_id"])
        documents = [
            d for _, _, d in course_search_candidates(
                db, version=version, stage_ids=("STG-01-1",), include_structured=True
            )
        ]
    index = BM25Index(documents)
    assert index.rank("seek synthetic term")[0] == "KP-01-001"
    assert index.rank("protection fault")[0] == "KP-01-001"
    assert all("HIDDEN_SECRET_SENTINEL" not in d.text for d in documents)


def test_school_index_includes_visible_table_headers() -> None:
    lessons = static_lessons()
    lesson = next(
        item
        for item in lessons
        if any(
            block["block_type"] == "table" and block.get("payload", {}).get("headers")
            for block in item["blocks"]
        )
    )
    table = next(block for block in lesson["blocks"] if block["block_type"] == "table")
    header = table["payload"]["headers"][0]
    document = next(item for item in school_search_candidates() if item.key == lesson["key"])
    assert header in document.text
