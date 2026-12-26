from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from os_agent_system.core.database import Database
from os_agent_system.modules.content.approval import (
    ContentApprovalBlocked,
    apply_teacher_approval,
)
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    KnowledgePoint,
    LearningStage,
    RemediationRoute,
    StageBlueprint,
)


def approval_payload(workbook_sha256: str) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "content_version": "v1.9",
        "workbook_sha256": workbook_sha256,
        "assets_sha256": "b" * 64,
        "approval_status": "approved",
        "approved_by": {
            "name": "王老师",
            "role": "操作系统课程教师",
            "organization": "上海海洋大学",
            "approved_at": "2026-07-30",
        },
        "decisions": {
            "mastery_rules": {
                f"MR-{index:02d}": {"decision": "approved"}
                for index in range(1, 11)
            },
            "stage_blueprints": {
                "decision": "approved_with_modification",
                "exceptions": [
                    {
                        "stage_id": "STG-05-2",
                        "field": "可用题目数量",
                        "from": 126,
                        "to": 125,
                        "add_questions": False,
                    }
                ],
            },
            "remediation_routes": {"decision": "approved"},
        },
    }


def seed_ready_version(database: Database, workbook_sha256: str) -> str:
    with database.session_factory.begin() as session:
        version = ContentVersion(
            label="v1.9",
            workbook_sha256=workbook_sha256,
            assets_sha256="b" * 64,
            source_workbook="/fixture/v1.9.xlsx",
            source_assets="/fixture/assets",
            status="staging",
            validation_status="ready",
            validation_report={
                "gates": {
                    "source_integrity": "passed",
                    "teacher_parameters": "passed",
                    "runtime_grading": "passed",
                    "retest_pool": "passed",
                }
            },
            teacher_approved=False,
        )
        session.add(version)
        session.flush()
        version.materialization_sha256 = content_materialization_sha256(
            session,
            version.id,
        )
        return version.id


def write_approval(tmp_path: Path, payload: dict[str, object]) -> Path:
    target = tmp_path / "teacher-approval.json"
    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target


def test_apply_teacher_approval_marks_ready_version_approved_without_publishing(
    database: Database,
    tmp_path: Path,
) -> None:
    workbook_sha256 = "a" * 64
    version_id = seed_ready_version(database, workbook_sha256)
    approval_path = write_approval(tmp_path, approval_payload(workbook_sha256))

    with database.session_factory.begin() as session:
        result = apply_teacher_approval(session, approval_path)

    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, version_id)

    assert result.content_version_id == version_id
    assert result.status == "approved"
    assert result.teacher_approved is True
    assert version is not None
    assert version.status == "approved"
    assert version.teacher_approved is True
    assert version.published_at is None
    evidence = version.validation_report["teacher_approval"]
    assert evidence["approval_file_sha256"] == result.approval_file_sha256
    assert evidence["approved_by"]["name"] == "王老师"
    assert evidence["approved_by"]["organization"] == "上海海洋大学"


def test_approval_hash_and_payload_use_the_same_single_read(database, tmp_path, monkeypatch):
    seed_ready_version(database, "a" * 64)
    path = write_approval(tmp_path, approval_payload("a" * 64))
    original = path.read_bytes()
    read_bytes = Path.read_bytes
    count = 0

    def changing_read(file):
        nonlocal count
        data = read_bytes(file)
        if file == path:
            count += 1
            # Simulate the file changing after it was read, before approval.
            file.write_text('{"unrelated":"replacement"}', encoding="utf-8")
        return data

    monkeypatch.setattr(Path, "read_bytes", changing_read)
    with database.session_factory.begin() as session:
        result = apply_teacher_approval(session, path)
    assert count == 1
    assert result.approval_file_sha256 == hashlib.sha256(original).hexdigest()


@pytest.mark.parametrize("legacy_status,expected", [
    ("教师审批通过，保留实证校准", "approved"), ("excluded", "excluded"),
])
def test_teacher_approval_canonicalizes_runtime_parameter_states(
    database: Database,
    tmp_path: Path,
    legacy_status: str,
    expected: str,
) -> None:
    workbook_sha256 = "e" * 64
    version_id = seed_ready_version(database, workbook_sha256)
    with database.session_factory.begin() as session:
        point = KnowledgePoint(
            content_version_id=version_id,
            source_id="KP-APPROVAL",
            chapter_order=1,
            chapter="测试章节",
            node_type="knowledge_point",
            name="审批状态",
            review_status="approved",
        )
        stage = LearningStage(
            content_version_id=version_id,
            source_id="STG-APPROVAL",
            stage_order=1,
            chapter_order=1,
            chapter="测试章节",
            difficulty_level="基础",
            objective="验证运行时审批状态",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status=legacy_status,
        )
        session.add_all([point, stage])
        session.flush()
        session.add_all(
            [
                StageBlueprint(
                    content_version_id=version_id,
                    source_id="TB-APPROVAL",
                    stage_id=stage.id,
                    question_count=2,
                    pass_line=0.8,
                    retest_opportunities=2,
                    available_question_count=6,
                    parameter_status=legacy_status,
                ),
                RemediationRoute(
                    content_version_id=version_id,
                    source_id="RR-APPROVAL",
                    knowledge_point_id=point.id,
                    stage_id=stage.id,
                    trigger_condition="未通过",
                    weakness_description="审批状态测试",
                    steps="复习后重测",
                    completion_standard="完成重测",
                    retest_strategy="薄弱点小题量重测",
                    rule_status=legacy_status,
                ),
            ]
        )
        session.flush()
        version = session.get(ContentVersion, version_id)
        assert version is not None
        version.materialization_sha256 = content_materialization_sha256(
            session,
            version_id,
        )

    approval_path = write_approval(tmp_path, approval_payload(workbook_sha256))
    with database.session_factory.begin() as session:
        apply_teacher_approval(session, approval_path)

    with database.session_factory() as session:
        stage = session.query(LearningStage).one()
        blueprint = session.query(StageBlueprint).one()
        route = session.query(RemediationRoute).one()
        version = session.get(ContentVersion, version_id)
        assert version is not None
        assert stage.parameter_status == expected
        assert blueprint.parameter_status == expected
        assert route.rule_status == expected
        assert version.materialization_sha256 == content_materialization_sha256(
            session,
            version_id,
        )


def test_reapplying_approval_blocks_legacy_approved_runtime_states(
    database: Database,
    tmp_path: Path,
) -> None:
    workbook_sha256 = "f" * 64
    version_id = seed_ready_version(database, workbook_sha256)
    approval_path = write_approval(tmp_path, approval_payload(workbook_sha256))
    approval_sha256 = hashlib.sha256(approval_path.read_bytes()).hexdigest()
    with database.session_factory.begin() as session:
        stage = LearningStage(
            content_version_id=version_id,
            source_id="STG-LEGACY",
            stage_order=1,
            chapter="测试章节",
            difficulty_level="基础",
            objective="验证旧审批状态",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="教师审批通过，保留实证校准",
        )
        session.add(stage)
        session.flush()
        version = session.get(ContentVersion, version_id)
        assert version is not None
        version.status = "approved"
        version.teacher_approved = True
        version.validation_report = {
            **version.validation_report,
            "teacher_approval": {
                "approval_file_sha256": approval_sha256,
            },
        }
        version.materialization_sha256 = content_materialization_sha256(
            session,
            version_id,
        )

    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentApprovalBlocked) as blocked,
    ):
        apply_teacher_approval(session, approval_path)

    assert [item.code for item in blocked.value.blockers] == [
        "runtime_parameter_state_not_canonical"
    ]
    with database.session_factory() as session:
        stage = session.query(LearningStage).one()
        assert stage.parameter_status == "教师审批通过，保留实证校准"


def test_teacher_parameters_can_be_bound_while_runtime_release_gates_block(
    database: Database,
    tmp_path: Path,
) -> None:
    workbook_sha256 = "d" * 64
    version_id = seed_ready_version(database, workbook_sha256)
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        version.validation_status = "blocked"
        version.validation_report["gates"] = {
            "source_integrity": "passed",
            "teacher_parameters": "passed",
            "runtime_grading": "blocked",
            "retest_pool": "blocked",
        }
    approval_path = write_approval(
        tmp_path,
        approval_payload(workbook_sha256),
    )

    with database.session_factory.begin() as session:
        result = apply_teacher_approval(session, approval_path)

    assert result.status == "approved"
    assert result.teacher_approved is True
    with database.session_factory() as session:
        version = session.get(ContentVersion, version_id)
        assert version is not None
        assert version.validation_status == "blocked"
        assert version.teacher_approved is True


def test_apply_teacher_approval_rejects_missing_identity_and_pending_decisions(
    database: Database,
    tmp_path: Path,
) -> None:
    workbook_sha256 = "c" * 64
    version_id = seed_ready_version(database, workbook_sha256)
    payload = approval_payload(workbook_sha256)
    approved_by = payload["approved_by"]
    assert isinstance(approved_by, dict)
    approved_by["name"] = ""
    decisions = payload["decisions"]
    assert isinstance(decisions, dict)
    mastery_rules = decisions["mastery_rules"]
    assert isinstance(mastery_rules, dict)
    mastery_rules["MR-10"] = {"decision": "pending"}
    approval_path = write_approval(tmp_path, payload)

    with (
        database.session_factory.begin() as session,
        pytest.raises(ContentApprovalBlocked) as blocked,
    ):
        apply_teacher_approval(session, approval_path)

    assert {item.code for item in blocked.value.blockers} == {
        "approver_identity_incomplete",
        "mastery_rule_decision_incomplete",
    }
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, version_id)
    assert version is not None
    assert version.status == "staging"
    assert version.teacher_approved is False
