from __future__ import annotations

import pytest
from sqlalchemy import select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import KnowledgePoint, LayeredContent
from os_agent_system.modules.qa.record_course_retrieval import has_exclusive_unscoped_match


@pytest.mark.parametrize(("question", "expected_block"), [
    ("请用简单的例子解释操作系统怎样管理资源。", False),
    ("请用简单的例子解释OS怎样管理资源。", False),
    ("请解释原子操作", True),
    ("请解释原子操作中怎样管理资源", True),
    ("请解释操作系统中的原子操作", True),
    ("请用简单的例子解释cost怎样管理资源。", True),
])
def test_named_approved_concept_is_not_outscored_by_incidental_excerpt_words(
    database: Database, seeded_ids: dict[str, str], question: str, expected_block: bool,
) -> None:
    with database.session_factory.begin() as session:
        point = session.scalar(select(KnowledgePoint).where(
            KnowledgePoint.source_id == "KP-01-001"
        ))
        assert point is not None
        point.name = "操作系统"
        point.aliases = ["OS"]
        session.add(LayeredContent(
            content_version_id=seeded_ids["content_version_id"], source_id="LC-SCOPED",
            knowledge_point_id=point.id, review_status="approved",
            beginner_explanation="操作系统管理计算机资源。",
            reinforcement_explanation="统一管理计算机资源。",
        ))
        outside = KnowledgePoint(
            content_version_id=seeded_ids["content_version_id"], source_id="KP-OUTSIDE",
            name="原子操作", node_type="知识点", chapter="扩展",
            review_status="approved", aliases=[],
        )
        session.add(outside)
        session.flush()
        session.add(LayeredContent(
            content_version_id=seeded_ids["content_version_id"], source_id="LC-OUTSIDE",
            knowledge_point_id=outside.id, review_status="approved",
            beginner_explanation="原子操作。请用简单的例子解释怎样管理资源。",
        ))
    with database.session_factory() as session:
        assert has_exclusive_unscoped_match(
            session, content_version_id=seeded_ids["content_version_id"],
            question=question, in_scope_stage_source_ids=("STG-01-1",),
        ) is expected_block
