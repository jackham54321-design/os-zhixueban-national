from __future__ import annotations

from os_agent_system.core.database import Database
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    KnowledgePoint,
    TeachingContentBlock,
)


def test_legacy_version_without_teaching_blocks_keeps_its_digest_contract(
    database: Database,
) -> None:
    with database.session_factory() as session:
        digest = content_materialization_sha256(
            session,
            "fixed-legacy-version",
        )

    assert digest == "a9aabe000e866473f50f9a7bc7dbbcd6278b592f7a566cbf9e1f05a6e0dbcd66"


def test_teaching_block_change_invalidates_the_materialization_digest(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        version = ContentVersion(
            label="wangdao-materialization",
            workbook_sha256="a" * 64,
            assets_sha256="b" * 64,
            source_workbook="/fixture/wangdao.xlsx",
            source_assets="/fixture/wangdao-assets",
            status="approved",
            validation_status="ready",
            teacher_approved=True,
        )
        session.add(version)
        session.flush()
        point = KnowledgePoint(
            content_version_id=version.id,
            source_id="WD408-KP-MAT-001",
            chapter_order=1,
            chapter="计算机系统概述",
            learning_unit="1.1 计算机系统层次结构",
            node_type="knowledge_point",
            name="物化哈希测试点",
            review_status="approved",
        )
        session.add(point)
        session.flush()
        block = TeachingContentBlock(
            content_version_id=version.id,
            source_id="WD408-BLK-MAT-001",
            knowledge_point_id=point.id,
            block_order=1,
            block_type="paragraph",
            text="第一版正文",
            source_reference="印刷页1 · PDF物理页12",
            review_status="approved",
        )
        session.add(block)
        session.flush()
        first_digest = content_materialization_sha256(session, version.id)

        block.text = "第二版正文"
        session.flush()
        second_digest = content_materialization_sha256(session, version.id)

    assert first_digest != second_digest
