from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.models import (
    ContentStagingRow,
    ContentVersion,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
)
from os_agent_system.modules.content.publisher import (
    ContentReleaseBlocked,
    publish_content_version,
)
from os_agent_system.modules.content.validator import (
    split_aliases,
    split_ids,
    validate_content_package,
)

KG_ROOT = Path(__file__).resolve().parents[3]
WORKBOOK = (
    KG_ROOT
    / "outputs"
    / "20260715-os-agent-data-cleaning"
    / "操作系统课程智能体_清洗数据_v1.8.xlsx"
)
V19_WORKBOOK = (
    KG_ROOT
    / "outputs"
    / "20260730-os-agent-teacher-approval"
    / "操作系统课程智能体_教师审批修订版_v1.9.xlsx"
)
V19_ADAPTIVE_WORKBOOK = (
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


def test_split_ids_supports_workbook_delimiters() -> None:
    assert split_ids("KP-1\u3001KP-2\uFF1BKP-3, KP-4") == [
        "KP-1",
        "KP-2",
        "KP-3",
        "KP-4",
    ]


def test_split_aliases_preserves_spaces_inside_english_phrases() -> None:
    assert split_aliases("PCB;Process Control Block\uFF1B进程控制块") == [
        "PCB",
        "Process Control Block",
        "进程控制块",
    ]


@pytest.mark.skipif(
    not V19_ADAPTIVE_WORKBOOK.is_file() or not ASSETS.is_dir(),
    reason="v1.9 adaptive package absent",
)
def test_legacy_v19_package_is_outside_final_review_v3_inventory_validation() -> None:
    report = validate_content_package(V19_ADAPTIVE_WORKBOOK, ASSETS)

    assert not {
        finding.code
        for finding in report.findings
        if finding.code.startswith("final_review_")
    }


@pytest.mark.skipif(not WORKBOOK.is_file() or not ASSETS.is_dir(), reason="v1.8 package absent")
def test_v18_runtime_grading_passes_but_teacher_and_retest_gates_remain() -> None:
    report = validate_content_package(WORKBOOK, ASSETS)

    assert report.status == "blocked"
    assert report.gates == {
        "source_integrity": "passed",
        "teacher_parameters": "blocked",
        "runtime_grading": "passed",
        "retest_pool": "blocked",
    }
    assert report.metrics["workbook_sheet_count"] == 19
    assert report.metrics["formal_knowledge_point_count"] == 327
    assert report.metrics["sheet_counts"]["题库"] == 1781
    assert report.metrics["sheet_counts"]["补弱路线"] == 327
    assert report.metrics["formula_error_count"] == 0
    assert report.metrics["duplicate_id_count"] == 0
    assert report.metrics["orphan_reference_count"] == 0
    assert report.metrics["missing_asset_count"] == 0
    findings_by_code = {
        code: [finding for finding in report.findings if finding.code == code]
        for code in {finding.code for finding in report.findings}
    }
    assert set(findings_by_code) == {
        "blueprint_pool_count_mismatch",
        "runtime_retest_pool_not_guaranteed",
        "teacher_parameters_unapproved",
    }
    assert findings_by_code["blueprint_pool_count_mismatch"][0].details == {
        "stage_id": "STG-05-2",
        "declared_available_question_count": 126,
        "actual_available_question_count": 125,
    }
    assert findings_by_code["teacher_parameters_unapproved"][0].details == {
        "counts_by_sheet": {
            "学习阶段": 21,
            "阶段测试蓝图": 21,
            "掌握度规则": 6,
            "补弱路线": 327,
        },
        "total": 375,
    }
    assert report.metrics["runtime_grading_unsupported_default_question_count"] == 0
    assert report.metrics["runtime_retest_pool_blocker_count"] == 7


@pytest.mark.skipif(
    not V19_WORKBOOK.is_file() or not ASSETS.is_dir(),
    reason="v1.9 package absent",
)
def test_v19_runtime_grading_passes_but_seven_retest_pools_still_fail_closed() -> None:
    report = validate_content_package(V19_WORKBOOK, ASSETS)

    assert report.status == "blocked"
    assert report.workbook_sha256 == (
        "94b11d0905cb3cffd28c43718665fe7a82eba1865aa9200cd305ca72a073e91d"
    )
    assert report.gates == {
        "source_integrity": "passed",
        "teacher_parameters": "passed",
        "runtime_grading": "passed",
        "retest_pool": "blocked",
    }
    assert {
        finding.code for finding in report.findings
    } == {"runtime_retest_pool_not_guaranteed"}
    assert report.metrics["sheet_counts"]["题库"] == 1781
    assert report.metrics["sheet_counts"]["阶段测试蓝图"] == 21
    assert report.metrics["sheet_counts"]["补弱路线"] == 327
    assert report.metrics["runtime_grading_unsupported_default_question_count"] == 0
    assert report.metrics["runtime_retest_pool_blocker_count"] == 7
    assert {
        finding.details["stage_id"]
        for finding in report.findings
        if finding.code == "runtime_retest_pool_not_guaranteed"
    } == {
        "STG-03-3",
        "STG-04-1",
        "STG-04-3",
        "STG-05-1",
        "STG-05-3",
        "STG-07-3",
        "STG-08-3",
    }


@pytest.mark.skipif(
    not V19_ADAPTIVE_WORKBOOK.is_file() or not ASSETS.is_dir(),
    reason="v1.9 adaptive package absent",
)
def test_teacher_approved_adaptive_retest_policy_closes_all_retest_pool_gaps() -> None:
    report = validate_content_package(V19_ADAPTIVE_WORKBOOK, ASSETS)

    assert report.status == "ready"
    assert report.gates == {
        "source_integrity": "passed",
        "teacher_parameters": "passed",
        "runtime_grading": "passed",
        "retest_pool": "passed",
    }
    assert report.metrics["runtime_retest_pool_blocker_count"] == 0
    assert report.metrics["adaptive_retest_blueprint_count"] == 21
    assert report.metrics["adaptive_retest_minimum_question_count"] == 2
    assert not {
        finding.code
        for finding in report.findings
        if finding.code == "runtime_retest_pool_not_guaranteed"
    }


@pytest.mark.skipif(
    not V19_ADAPTIVE_WORKBOOK.is_file() or not ASSETS.is_dir(),
    reason="v1.9 adaptive package absent",
)
def test_stage_content_preserves_workbook_knowledge_point_order(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        result = stage_content_package(
            session,
            V19_ADAPTIVE_WORKBOOK,
            ASSETS,
            "v1.9-position-test",
        )

    with database.session_factory() as session:
        stages = list(
            session.scalars(
                select(LearningStage)
                .where(LearningStage.content_version_id == result.content_version_id)
                .order_by(LearningStage.stage_order, LearningStage.source_id)
            )
        )
        for stage in stages:
            staging = session.scalar(
                select(ContentStagingRow).where(
                    ContentStagingRow.content_version_id == result.content_version_id,
                    ContentStagingRow.sheet_name == "学习阶段",
                    ContentStagingRow.source_key == stage.source_id,
                )
            )
            assert staging is not None
            actual = list(
                session.scalars(
                    select(KnowledgePoint.source_id)
                    .join(
                        LearningStageKnowledgePoint,
                        LearningStageKnowledgePoint.knowledge_point_id
                        == KnowledgePoint.id,
                    )
                    .where(LearningStageKnowledgePoint.stage_id == stage.id)
                    .order_by(LearningStageKnowledgePoint.position)
                )
            )
            assert actual == split_ids(staging.payload.get("知识点ID清单"))


@pytest.mark.skipif(not WORKBOOK.is_file() or not ASSETS.is_dir(), reason="v1.8 package absent")
def test_v18_can_be_staged_idempotently_but_not_published(
    database: Database,
    tmp_path: Path,
) -> None:
    with database.session_factory.begin() as db_session:
        first = stage_content_package(db_session, WORKBOOK, ASSETS, "v1.8")

    # Simulate a staging record produced by an older validator that missed
    # the workbook's explicit "非教师签字" status.
    approval_path = tmp_path / "teacher-approval.json"
    approval_path.write_text('{"status":"approved"}', encoding="utf-8")
    approval_sha256 = hashlib.sha256(approval_path.read_bytes()).hexdigest()
    with database.session_factory.begin() as db_session:
        stale = db_session.get(ContentVersion, first.content_version_id)
        assert stale is not None
        stale.status = "approved"
        stale.teacher_approved = True
        stale.validation_status = "ready"
        stale.validation_report = {
            **stale.validation_report,
            "status": "ready",
            "gates": {
                "source_integrity": "passed",
                "teacher_parameters": "passed",
                "retest_pool": "passed",
            },
            "teacher_approval": {
                "approval_file": str(approval_path),
                "approval_file_sha256": approval_sha256,
            },
        }
        stale.validation_report["normalized_counts"].pop("stage_knowledge_links")
    approval_path.write_text('{"status":"changed"}', encoding="utf-8")

    with database.session_factory.begin() as db_session:
        repeated = stage_content_package(db_session, WORKBOOK, ASSETS, "v1.8-repeat")
        version = db_session.get(ContentVersion, first.content_version_id)
        staging_count = db_session.scalar(select(func.count()).select_from(ContentStagingRow))

    assert first.created is True
    assert repeated.created is False
    assert repeated.content_version_id == first.content_version_id
    assert first.status == "staging"
    assert first.validation_status == "blocked"
    assert repeated.validation_status == "blocked"
    assert version is not None
    assert version.validation_report["gates"]["teacher_parameters"] == "blocked"
    assert version.teacher_approved is False
    assert version.status == "staging"
    assert "teacher_approval" not in version.validation_report
    assert version.published_at is None
    assert staging_count is not None and staging_count > 5_000
    assert first.counts["knowledge_points"] == 331
    assert first.counts["questions"] == 1781
    assert first.counts["learning_stages"] == 21
    assert first.counts.get("stage_knowledge_links") == 327
    assert repeated.counts.get("stage_knowledge_links") == 327
    assert first.counts["remediation_routes"] == 327
    assert first.counts["content_assets"] == 179

    with (
        database.session_factory.begin() as db_session,
        pytest.raises(ContentReleaseBlocked) as blocked,
    ):
        publish_content_version(
            db_session,
            first.content_version_id,
            publisher_id="teacher-not-yet-authorized",
            course_id="not-a-real-course",
        )
    assert {item.code for item in blocked.value.blockers} == {
        "validation_not_ready",
        "runtime_parameters_not_canonical",
    }
