from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    KnowledgePoint,
    LearningStage,
    TeachingContentBlock,
)

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations/versions/f1a3c5d7e9b2_add_teaching_content_blocks.py"
)


def _migration_module():
    spec = importlib.util.spec_from_file_location(
        "teaching_content_blocks_migration",
        MIGRATION_PATH,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _version(*, suffix: str) -> ContentVersion:
    return ContentVersion(
        label=f"wangdao-blocks-{suffix}",
        workbook_sha256=suffix * 64,
        assets_sha256=suffix.upper() * 64,
        source_workbook=f"/fixture/{suffix}.xlsx",
        source_assets=f"/fixture/{suffix}-assets",
        status="approved",
        validation_status="ready",
        teacher_approved=True,
    )


def _point(version_id: str, *, suffix: str) -> KnowledgePoint:
    return KnowledgePoint(
        content_version_id=version_id,
        source_id=f"WD408-KP-{suffix}",
        chapter_order=1,
        chapter="计算机系统概述",
        learning_unit="1.1 计算机系统层次结构",
        node_type="knowledge_point",
        name=f"王道知识点 {suffix}",
        review_status="approved",
    )


def test_teaching_block_round_trips_structured_payload(database: Database) -> None:
    with database.session_factory.begin() as session:
        version = _version(suffix="a")
        session.add(version)
        session.flush()
        point = _point(version.id, suffix="01-001")
        session.add(point)
        session.flush()
        block = TeachingContentBlock(
            content_version_id=version.id,
            source_id="WD408-BLK-01-001-001",
            knowledge_point_id=point.id,
            block_order=1,
            block_type="bullet_list",
            title="操作系统的特征",
            text=None,
            payload={"items": ["并发", "共享", "虚拟", "异步"]},
            asset_source_id=None,
            source_reference="第1章 · 印刷页2 · PDF物理页13",
            review_status="approved",
        )
        session.add(block)
        session.flush()
        block_id = block.id

    with database.session_factory() as session:
        persisted = session.get(TeachingContentBlock, block_id)
        assert persisted is not None
        assert persisted.block_order == 1
        assert persisted.block_type == "bullet_list"
        assert persisted.payload == {"items": ["并发", "共享", "虚拟", "异步"]}
        assert persisted.source_reference == "第1章 · 印刷页2 · PDF物理页13"


@pytest.mark.parametrize(
    ("block_type", "review_status", "block_order"),
    [
        ("html", "approved", 1),
        ("paragraph", "published", 1),
        ("paragraph", "approved", 0),
    ],
)
def test_teaching_block_rejects_invalid_enums_or_order(
    database: Database,
    block_type: str,
    review_status: str,
    block_order: int,
) -> None:
    with database.session_factory() as session:
        version = _version(suffix="b")
        session.add(version)
        session.flush()
        point = _point(version.id, suffix="01-002")
        session.add(point)
        session.flush()
        session.add(
            TeachingContentBlock(
                content_version_id=version.id,
                source_id="WD408-BLK-INVALID",
                knowledge_point_id=point.id,
                block_order=block_order,
                block_type=block_type,
                text="测试正文",
                source_reference="印刷页2 · PDF物理页13",
                review_status=review_status,
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()


def test_teaching_block_position_is_unique_within_a_point(database: Database) -> None:
    with database.session_factory() as session:
        version = _version(suffix="c")
        session.add(version)
        session.flush()
        point = _point(version.id, suffix="01-003")
        session.add(point)
        session.flush()
        first = TeachingContentBlock(
            content_version_id=version.id,
            source_id="WD408-BLK-01-003-001",
            knowledge_point_id=point.id,
            block_order=1,
            block_type="paragraph",
            text="第一段",
            source_reference="印刷页3 · PDF物理页14",
            review_status="approved",
        )
        session.add(first)
        session.commit()
        session.add(
            TeachingContentBlock(
                content_version_id=version.id,
                source_id="WD408-BLK-01-003-002",
                knowledge_point_id=point.id,
                block_order=1,
                block_type="summary",
                text="重复位置",
                source_reference="印刷页3 · PDF物理页14",
                review_status="approved",
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()


def test_teaching_block_source_id_is_unique_within_a_version(
    database: Database,
) -> None:
    with database.session_factory() as session:
        version = _version(suffix="e")
        session.add(version)
        session.flush()
        first_point = _point(version.id, suffix="01-004")
        second_point = _point(version.id, suffix="01-005")
        session.add_all([first_point, second_point])
        session.flush()
        session.add(
            TeachingContentBlock(
                content_version_id=version.id,
                source_id="WD408-BLK-SHARED-SOURCE",
                knowledge_point_id=first_point.id,
                block_order=1,
                block_type="paragraph",
                text="第一个块",
                source_reference="印刷页4 · PDF物理页15",
                review_status="approved",
            )
        )
        session.commit()
        session.add(
            TeachingContentBlock(
                content_version_id=version.id,
                source_id="WD408-BLK-SHARED-SOURCE",
                knowledge_point_id=second_point.id,
                block_order=1,
                block_type="paragraph",
                text="重复来源 ID",
                source_reference="印刷页5 · PDF物理页16",
                review_status="approved",
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()


def test_learning_stage_round_trips_wangdao_section_title(database: Database) -> None:
    with database.session_factory.begin() as session:
        version = _version(suffix="d")
        session.add(version)
        session.flush()
        stage = LearningStage(
            content_version_id=version.id,
            source_id="WD408-STG-01-01",
            stage_order=1,
            chapter_order=1,
            chapter="计算机系统概述",
            section_title="1.1 计算机系统层次结构",
            difficulty_level="基础",
            objective="按王道顺序学习本节",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add(stage)
        session.flush()
        stage_id = stage.id

    with database.session_factory() as session:
        persisted = session.get(LearningStage, stage_id)
        assert persisted is not None
        assert persisted.section_title == "1.1 计算机系统层次结构"


def test_migration_upgrade_and_downgrade_manage_blocks_and_section_title(
    sqlite_engine: Engine,
) -> None:
    migration = _migration_module()
    with sqlite_engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=ON"))
        connection.execute(text("CREATE TABLE content_versions (id TEXT PRIMARY KEY)"))
        connection.execute(
            text(
                "CREATE TABLE knowledge_points ("
                "id TEXT PRIMARY KEY, content_version_id TEXT NOT NULL)"
            )
        )
        connection.execute(text("CREATE TABLE learning_stages (id TEXT PRIMARY KEY)"))
        migration.op = Operations(MigrationContext.configure(connection))

        migration.upgrade()

        schema = inspect(connection)
        assert "teaching_content_blocks" in schema.get_table_names()
        assert "section_title" in {
            column["name"] for column in schema.get_columns("learning_stages")
        }
        connection.execute(text("INSERT INTO content_versions VALUES ('version-1')"))
        connection.execute(
            text("INSERT INTO knowledge_points VALUES ('point-1', 'version-1')")
        )
        connection.execute(
            text(
                "INSERT INTO teaching_content_blocks "
                "(id, content_version_id, source_id, knowledge_point_id, "
                "block_order, block_type, source_reference, review_status) "
                "VALUES ('block-1', 'version-1', 'WD408-BLK-1', 'point-1', "
                "1, 'paragraph', '印刷页1', 'approved')"
            )
        )
        with pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO teaching_content_blocks "
                    "(id, content_version_id, source_id, knowledge_point_id, "
                    "block_order, block_type, source_reference, review_status) "
                    "VALUES ('block-2', 'version-1', 'WD408-BLK-2', 'point-1', "
                    "2, 'html', '印刷页1', 'approved')"
                )
            )

        migration.downgrade()

        schema = inspect(connection)
        assert "teaching_content_blocks" not in schema.get_table_names()
        assert "section_title" not in {
            column["name"] for column in schema.get_columns("learning_stages")
        }
