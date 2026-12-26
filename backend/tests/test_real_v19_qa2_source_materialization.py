from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import select

from os_agent_system.core.database import Base, Database
from os_agent_system.modules import models as domain_models  # noqa: F401
from os_agent_system.modules.content.importer import (
    ContentImportBlocked,
    stage_content_package,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    KnowledgePoint,
    LayeredContent,
)
from os_agent_system.modules.qa.source_retrieval import (
    SOURCE_MATERIAL_RAW_KEY,
    retrieve_source_excerpts,
    source_excerpts_from_payload,
)

KG_ROOT = Path(__file__).resolve().parents[3]
V19_WORKBOOK = (
    KG_ROOT
    / "outputs"
    / "20260730-os-agent-retest-policy"
    / "操作系统课程智能体_教师审批修订版_v1.9.xlsx"
)
ASSETS = (
    KG_ROOT
    / "outputs"
    / "20260715-os-agent-data-cleaning"
    / "操作系统课程智能体_清洗数据_v1.7.assets"
)


@pytest.mark.skipif(
    not V19_WORKBOOK.is_file() or not ASSETS.is_dir(),
    reason="v1.9 package absent",
)
def test_real_v19_materializes_version_bound_novel_source_excerpts(
    tmp_path: Path,
) -> None:
    database = Database(f"sqlite+pysqlite:///{tmp_path / 'qa2.db'}")
    Base.metadata.create_all(database.engine)
    try:
        with database.session_factory.begin() as session:
            imported = stage_content_package(session, V19_WORKBOOK, ASSETS, "v1.9")

        with database.session_factory() as session:
            version = session.get(ContentVersion, imported.content_version_id)
            assert version is not None
            points = list(
                session.scalars(
                    select(KnowledgePoint).where(
                        KnowledgePoint.content_version_id
                        == imported.content_version_id,
                        KnowledgePoint.review_status == "approved",
                    )
                )
            )
            materialized = [
                point
                for point in points
                if point.raw_data.get(SOURCE_MATERIAL_RAW_KEY) is not None
            ]
            target = next(
                point for point in points if point.source_id == "KP-01-002"
            )
            layered = session.scalar(
                select(LayeredContent).where(
                    LayeredContent.knowledge_point_id == target.id
                )
            )
            assert layered is not None

        source_corpus = version.validation_report["qa_source_corpus"]
        assert source_corpus["status"] == "passed"
        assert source_corpus["source_count"] == 8
        assert len(source_corpus["manifest_sha256"]) == 64
        assert len(source_corpus["corpus_sha256"]) == 64
        assert len(materialized) == 188
        assert {point.chapter_order for point in materialized} == set(range(1, 9))
        serialized = json.dumps(
            [point.raw_data[SOURCE_MATERIAL_RAW_KEY] for point in materialized],
            ensure_ascii=False,
        )
        assert "/Users/" not in serialized
        assert "file://" not in serialized
        assert "图形用户界面" not in (layered.reinforcement_explanation or "")

        excerpts = source_excerpts_from_payload(
            target.raw_data[SOURCE_MATERIAL_RAW_KEY]
        )
        source_path = Path(str(target.raw_data["来源文件"]))
        assert target.raw_data[SOURCE_MATERIAL_RAW_KEY][
            "source_file_sha256"
        ] == hashlib.sha256(source_path.read_bytes()).hexdigest()
        selected = retrieve_source_excerpts(
            "微机操作系统怎样方便用户使用?",
            excerpts,
            limit=3,
        )
        assert selected
        assert "图形用户界面" in " ".join(item.text for item in selected)
        assert all(len(item.content_sha256) == 64 for item in excerpts)
    finally:
        database.engine.dispose()


@pytest.mark.skipif(
    not V19_WORKBOOK.is_file() or not ASSETS.is_dir(),
    reason="v1.9 package absent",
)
def test_real_v19_staging_fails_closed_when_a_bound_source_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target_name = "OS1第一章 操作系统引论.txt"
    original_read_bytes = Path.read_bytes

    def changed_source(path: Path) -> bytes:
        payload = original_read_bytes(path)
        if path.name == target_name:
            return payload + b"\nchanged-for-test"
        return payload

    monkeypatch.setattr(Path, "read_bytes", changed_source)
    database = Database(f"sqlite+pysqlite:///{tmp_path / 'qa2-blocked.db'}")
    Base.metadata.create_all(database.engine)
    try:
        with (
            database.session_factory.begin() as session,
            pytest.raises(ContentImportBlocked) as blocked,
        ):
            stage_content_package(session, V19_WORKBOOK, ASSETS, "v1.9")

        assert blocked.value.report.status == "blocked"
        assert blocked.value.report.gates["qa_source_corpus"] == "blocked"
        assert {
            finding.code for finding in blocked.value.report.findings
        } == {"qa_source_corpus_hash_mismatch"}
    finally:
        database.engine.dispose()
