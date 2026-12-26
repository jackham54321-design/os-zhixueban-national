from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    Role,
    StageBlueprint,
    TeachingContentBlock,
    UserRole,
)
from os_agent_system.modules.content.validator import sha256_asset_tree
from os_agent_system.modules.learning.exam_408 import (
    EXAM_408_PROMPT_FAMILY,
    Exam408ScopeIncomplete,
    load_exam_408,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    MasteryState,
    StageAttempt,
)

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _exam_binding_id(database: Database, course_id: str) -> str:
    with database.session_factory() as session:
        binding_id = session.scalar(select(CoursePathContentBinding.id).where(
            CoursePathContentBinding.course_id == course_id,
            CoursePathContentBinding.path_type == "exam_408",
            CoursePathContentBinding.status == "active",
        ))
        assert binding_id is not None
        return binding_id


def _activate_exam_408_binding(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.validation_report = {
            **(version.validation_report or {}),
            "content_origin": {
                "kind": "original",
                "course_path": "exam_408",
                "scope": "process_threads_pilot",
                "rights_status": "owned",
            },
        }
        session.add(
            CoursePathContentBinding(
                course_id=seeded_ids["course_id"],
                path_type="exam_408",
                content_version_id=seeded_ids["content_version_id"],
                status="active",
            )
        )


def _create_distinct_exam_408_version(
    database: Database,
    seeded_ids: dict[str, str],
    *,
    asset_relative_path: str | None = None,
    asset_sha256: str | None = None,
) -> dict[str, str]:
    with database.session_factory.begin() as session:
        version = ContentVersion(
            label="wangdao-os-2026-draft-v1",
            workbook_sha256="m" * 64,
            assets_sha256="M" * 64,
            source_workbook="/fixture/wangdao.xlsx",
            source_assets="/fixture/wangdao-assets",
            status="published",
            validation_status="ready",
            validation_report={
                "content_origin": {
                    "kind": "original",
                    "course_path": "exam_408",
                    "scope": "process_threads_pilot",
                    "rights_status": "owned",
                }
            },
            teacher_approved=True,
        )
        session.add(version)
        session.flush()
        point = KnowledgePoint(
            content_version_id=version.id,
            source_id="WD408-KP-01-001",
            chapter_order=1,
            chapter="计算机系统概述",
            learning_unit="1.1 计算机系统层次结构",
            node_type="knowledge_point",
            name="操作系统的概念",
            review_status="approved",
            raw_data={"来源文件": "2026操作系统王道", "来源位置": "第1页"},
        )
        stage = LearningStage(
            content_version_id=version.id,
            source_id="WD408-STG-01-01",
            stage_order=1,
            chapter_order=1,
            chapter="计算机系统概述",
            section_title="1.1 计算机系统层次结构",
            difficulty_level="基础",
            objective="按王道顺序学习计算机系统概述",
            pass_condition="得分达到 80%",
            failure_action="进入本节补弱",
            parameter_status="approved",
        )
        session.add_all([point, stage])
        session.flush()
        question = Question(
            content_version_id=version.id,
            source_id="WD408-Q-01-001",
            source_type="王道习题",
            chapter="计算机系统概述",
            learning_unit="1.1 计算机系统层次结构",
            question_type="single_choice",
            difficulty="基础",
            audience="408考研",
            prompt="操作系统是什么?",
            options={"A": "系统软件", "B": "应用软件"},
            standard_answer="A",
            explanation="按王道原书核验的测试夹具解析。",
            review_status="approved",
        )
        session.add(question)
        session.flush()
        content_rows: list[object] = [
            TeachingContentBlock(
                content_version_id=version.id,
                source_id="WD408-BLK-01-001-001",
                knowledge_point_id=point.id,
                block_order=1,
                block_type="paragraph",
                text="操作系统是计算机系统中的系统软件。",
                source_reference="印刷页1 · PDF物理页12",
                review_status="approved",
            ),
        ]
        if asset_relative_path is not None and asset_sha256 is not None:
            content_rows.extend(
                [
                    ContentAsset(
                        content_version_id=version.id,
                        source_id="WD408-ASSET-KP-01-001",
                        asset_scope="knowledge_point",
                        knowledge_point_source_id=point.source_id,
                        asset_type="diagram",
                        primary_relative_path=asset_relative_path,
                        hash_manifest=asset_sha256,
                        review_status="approved",
                    ),
                    TeachingContentBlock(
                        content_version_id=version.id,
                        source_id="WD408-BLK-01-001-002",
                        knowledge_point_id=point.id,
                        block_order=2,
                        block_type="image",
                        title="原书图示",
                        asset_source_id="WD408-ASSET-KP-01-001",
                        source_reference="印刷页1 · PDF物理页12",
                        review_status="approved",
                    ),
                ]
            )
        content_rows.extend(
            [
                LayeredContent(
                    content_version_id=version.id,
                    source_id="WD408-CNT-01-001",
                    knowledge_point_id=point.id,
                    exam_extension="王道绑定版本正文占位摘要。",
                    review_status="approved",
                ),
                LearningStageKnowledgePoint(
                    content_version_id=version.id,
                    stage_id=stage.id,
                    knowledge_point_id=point.id,
                    position=1,
                ),
                QuestionKnowledgePoint(
                    question_id=question.id,
                    knowledge_point_id=point.id,
                    is_primary=True,
                    weight=1.0,
                ),
                QuestionGovernance(
                    content_version_id=version.id,
                    question_id=question.id,
                    standardized_type="single_choice",
                    auto_score_eligibility="eligible",
                    source_governance_status="approved",
                    default_pool_eligible=True,
                ),
                StageBlueprint(
                    content_version_id=version.id,
                    source_id="WD408-BP-01-01",
                    stage_id=stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=1,
                    available_question_count=1,
                    parameter_status="approved",
                ),
                CoursePathContentBinding(
                    course_id=seeded_ids["course_id"],
                    path_type="exam_408",
                    content_version_id=version.id,
                    status="active",
                ),
            ]
        )
        session.add_all(content_rows)
        return {
            "content_version_id": version.id,
            "stage_source_id": stage.source_id,
            "point_source_id": point.source_id,
            "question_source_id": question.source_id,
        }


def _bind_asset_root(
    database: Database,
    content_version_id: str,
    root: Path,
) -> None:
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, content_version_id)
        assert version is not None
        version.assets_sha256 = sha256_asset_tree(root)[0]


def test_exam_408_is_hidden_until_scope_is_configured(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_exam_408_binding(database, seeded_ids)
    overview = client.get("/api/v1/learning/overview")
    assert overview.status_code == 200
    assert "exam_408" not in overview.json()[0]["available_paths"]

    missing = client.get(
        "/api/v1/learning/exam-408",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert missing.status_code == 409
    assert missing.json()["detail"]["code"] == "exam_408_unavailable"


def test_exam_408_opens_an_isolated_path_when_configured(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_v19_408_facts(database, seeded_ids)
    _activate_exam_408_binding(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = ["STG-01-1"]

    overview = client.get("/api/v1/learning/overview")
    assert overview.status_code == 200
    assert overview.json()[0]["available_paths"] == ["beginner", "exam_408"]

    review = client.get(
        "/api/v1/learning/exam-408",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert review.status_code == 200
    payload = review.json()
    assert payload["prompt_family"] == EXAM_408_PROMPT_FAMILY
    assert payload["algorithm_version"] == "exam-408-v1"
    assert payload["access_mode"] == "public"
    assert payload["stages"]
    assert payload["stages"][0]["chapter_order"] == 1
    assert all(
        "pathType=exam_408" in point["target_url"]
        for stage in payload["stages"]
        for point in stage["points"]
    )
    assert "final-review" not in payload["prompt_family"]

    position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
            "path_type": "exam_408",
            "stage_source_id": "STG-01-1",
            "knowledge_point_source_id": "KP-01-001",
            "client_event_id": "position:exam-408-isolated",
            "course_path_binding_id": _exam_binding_id(database, seeded_ids["course_id"]),
        },
    )
    assert position.status_code == 200
    assert position.json()["path_type"] == "exam_408"
    assert "pathType=exam_408" in position.json()["target_url"]


def test_exam_position_restore_rejects_old_page_and_replay_and_starts_new_path(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    from test_qa_api import _restore_exam_generation

    _activate_v19_408_facts(database, seeded_ids)
    _activate_exam_408_binding(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = ["STG-01-1"]
    params = {
        "course_id": seeded_ids["course_id"], "stage_source_id": "STG-01-1",
        "path_type": "exam_408",
    }
    point = client.get("/api/v1/learning/knowledge-points/KP-01-001", params=params)
    assert point.status_code == 200
    a1 = point.json()["course_path_binding_id"]
    assert a1 == _exam_binding_id(database, seeded_ids["course_id"])
    payload = {
        **params, "content_version_id": seeded_ids["content_version_id"],
        "knowledge_point_source_id": "KP-01-001", "course_path_binding_id": a1,
        "client_event_id": "position:exam-a1",
    }
    first = client.put("/api/v1/learning/position", json=payload)
    assert first.status_code == 200
    with database.session_factory.begin() as session:
        enrollment = session.scalar(select(Enrollment).where(
            Enrollment.course_id == seeded_ids["course_id"],
        ))
        assert enrollment is not None
        enrollment.learning_goal = "exam_408"
    assert client.get("/api/v1/learning/overview").json()[0]["continue_target"] is not None
    a2 = _restore_exam_generation(database, seeded_ids)
    session_response = client.post("/api/v1/learning/sessions", json={
        "course_id": seeded_ids["course_id"],
        "content_version_id": seeded_ids["content_version_id"],
        "learning_path_id": first.json()["path_id"], "stage_source_id": "STG-01-1",
    })
    assert session_response.status_code == 409
    assert session_response.json()["detail"]["code"] == "content_generation_changed"
    for stale in (
        payload,
        {**payload, "client_event_id": "position:old-page-new-event"},
        {**payload, "course_path_binding_id": a2},
        {key: value for key, value in payload.items() if key != "course_path_binding_id"},
    ):
        response = client.put("/api/v1/learning/position", json=stale)
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "content_generation_changed"
    overview = client.get("/api/v1/learning/overview").json()[0]
    assert overview["selected_learning_goal"] == "exam_408"
    assert overview["continue_target"] is None
    new_point = client.get("/api/v1/learning/knowledge-points/KP-01-001", params=params)
    assert new_point.json()["course_path_binding_id"] == a2
    fresh = client.put("/api/v1/learning/position", json={
        **payload, "course_path_binding_id": a2, "client_event_id": "position:exam-a2",
    })
    assert fresh.status_code == 200
    assert fresh.json()["path_id"] != first.json()["path_id"]
    with database.session_factory() as session:
        paths = list(session.scalars(select(LearningPath)))
        assert {path.course_path_binding_id for path in paths} == {a1, a2}
        events = list(session.scalars(select(LearningEvent).where(
            LearningEvent.event_type == "learning_position_updated",
        )))
        assert {event.payload["generation_binding_id"] for event in events} == {a1, a2}


def test_exam_roadmap_does_not_inherit_unbound_legacy_progress(
    client: TestClient, database: Database, seeded_ids: dict[str, str],
) -> None:
    _activate_v19_408_facts(database, seeded_ids)
    _activate_exam_408_binding(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = ["STG-01-1"]
    with database.session_factory.begin() as session:
        enrollment = session.scalar(select(Enrollment).where(
            Enrollment.course_id == seeded_ids["course_id"],
        ))
        assert enrollment is not None
        enrollment.learning_goal = "exam_408"
        path = LearningPath(
            user_id=enrollment.user_id, course_id=enrollment.course_id,
            content_version_id=seeded_ids["content_version_id"], path_type="exam_408",
            current_stage_source_id="STG-01-1", current_knowledge_point_source_id="KP-01-001",
        )
        session.add(path)
        session.flush()
        old_session = LearningSession(
            user_id=enrollment.user_id, course_id=enrollment.course_id,
            content_version_id=seeded_ids["content_version_id"], learning_path_id=path.id,
        )
        session.add(old_session)
        session.flush()
        session.add(StageAttempt(
            session_id=old_session.id, user_id=enrollment.user_id,
            course_id=enrollment.course_id, content_version_id=seeded_ids["content_version_id"],
            path_type="exam_408", stage_source_id="STG-01-1", blueprint_source_id="TB-01-1",
            attempt_number=1, random_seed=1, question_source_ids=[], passed=True,
        ))
    roadmap = client.get("/api/v1/learning/stages/STG-01-1/roadmap", params={
        "course_id": seeded_ids["course_id"], "path_type": "exam_408",
    })
    assert roadmap.status_code == 200
    assert roadmap.json()["stage"]["attempts_used"] == 0
    assert roadmap.json()["stage"]["latest_passed"] is None
    assert all(point["learning_state"] == "not_started"
               for segment in roadmap.json()["segments"] for point in segment["points"])
    overview = client.get("/api/v1/learning/overview").json()[0]
    assert overview["selected_learning_goal"] == "exam_408"
    assert overview["continue_target"] is None


def test_online_teacher_review_is_labeled_and_rejects_learning_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    pilot = _create_distinct_exam_408_version(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = [
        pilot["stage_source_id"]
    ]
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, pilot["content_version_id"])
        assert version is not None
        version.status = "staging"
        version.teacher_approved = False
        version.validation_report = {
            "content_origin": {
                "kind": "original",
                "course_path": "exam_408",
                "scope": "process_threads_pilot",
                "rights_status": "owned",
            }
        }
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.content_version_id == version.id
            )
        )
        assert binding is not None
        binding.status = "draft"
        reviewer_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        assert reviewer_id is not None
        role = session.scalar(
            select(Role).where(Role.code == "content_previewer")
        )
        if role is None:
            role = Role(code="content_previewer", name="内容预览者")
            session.add(role)
            session.flush()
        session.add(
            UserRole(
                user_id=reviewer_id,
                role_id=role.id,
                scope_type="content_version",
                scope_id=version.id,
            )
        )

    exam = client.get(
        "/api/v1/learning/exam-408",
        params={"course_id": seeded_ids["course_id"]},
    )
    point = client.get(
        f"/api/v1/learning/knowledge-points/{pilot['point_source_id']}",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": pilot["stage_source_id"],
            "path_type": "exam_408",
        },
    )
    before_counts: tuple[int, int]
    with database.session_factory() as session:
        before_counts = (
            int(session.scalar(select(func.count()).select_from(LearningPath)) or 0),
            int(session.scalar(select(func.count()).select_from(LearningEvent)) or 0),
        )
    position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": pilot["content_version_id"],
            "path_type": "exam_408",
            "stage_source_id": pilot["stage_source_id"],
            "knowledge_point_source_id": pilot["point_source_id"],
            "client_event_id": "position:teacher-review-must-stay-read-only",
        },
    )

    assert exam.status_code == 200
    assert exam.json()["access_mode"] == "teacher_review_online"
    assert point.status_code == 200
    assert point.json()["access_mode"] == "teacher_review_online"
    assert position.status_code == 409
    assert position.json()["detail"]["code"] == "teacher_review_read_only"
    with database.session_factory() as session:
        after_counts = (
            int(session.scalar(select(func.count()).select_from(LearningPath)) or 0),
            int(session.scalar(select(func.count()).select_from(LearningEvent)) or 0),
        )
    assert after_counts == before_counts


def test_exam_408_incomplete_scope_does_not_publish_an_empty_shell(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_exam_408_binding(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = ["STG-01-1", "STG-08-9"]
    overview = client.get("/api/v1/learning/overview")
    assert "exam_408" not in overview.json()[0]["available_paths"]
    response = client.get(
        "/api/v1/learning/exam-408",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "exam_408_scope_incomplete"


def test_exam_408_loader_rejects_a_scope_with_a_missing_stage(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory() as session:
        course = session.get(Course, seeded_ids["course_id"])
        content_version = session.get(
            ContentVersion,
            seeded_ids["content_version_id"],
        )
        assert course is not None
        assert content_version is not None

        with pytest.raises(Exam408ScopeIncomplete) as caught:
            load_exam_408(
                session,
                course=course,
                content_version=content_version,
                stage_source_ids=("STG-01-1", "STG-MISSING"),
            )

    assert caught.value.available_stages == 1
    assert caught.value.required_stages == 2


def test_exam_408_loader_rejects_one_empty_stage_inside_a_nonempty_scope(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        content_version = session.get(
            ContentVersion,
            seeded_ids["content_version_id"],
        )
        assert course is not None
        assert content_version is not None
        empty_stage = LearningStage(
            content_version_id=content_version.id,
            source_id="STG-EMPTY",
            stage_order=99,
            chapter_order=8,
            chapter="空模块",
            section_title="不应展示的空课",
            difficulty_level="基础",
            objective="空课必须失败关闭",
            pass_condition="得分达到 75%",
            failure_action="返回课程路线",
            parameter_status="approved",
        )
        session.add(empty_stage)
        session.flush()
        session.add(
            StageBlueprint(
                content_version_id=content_version.id,
                source_id="BP-EMPTY",
                stage_id=empty_stage.id,
                question_count=4,
                pass_line=0.75,
                retest_opportunities=1,
                available_question_count=7,
                parameter_status="approved",
            )
        )
        session.flush()

        with pytest.raises(Exam408ScopeIncomplete) as caught:
            load_exam_408(
                session,
                course=course,
                content_version=content_version,
                stage_source_ids=("STG-01-1", "STG-EMPTY"),
            )

    assert caught.value.available_stages == 1
    assert caught.value.required_stages == 2


def test_exam_408_loader_rejects_stages_without_approved_points(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        content_version = session.get(
            ContentVersion,
            seeded_ids["content_version_id"],
        )
        assert course is not None
        assert content_version is not None
        for point in session.scalars(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == content_version.id
            )
        ):
            point.review_status = "pending"
        session.flush()

        with pytest.raises(Exam408ScopeIncomplete) as caught:
            load_exam_408(
                session,
                course=course,
                content_version=content_version,
                stage_source_ids=("STG-01-1",),
            )

    assert caught.value.available_stages == 0
    assert caught.value.required_stages == 1


def test_exam_408_rejects_a_valid_but_incomplete_configured_subset(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_v19_408_facts(database, seeded_ids)
    with database.session_factory.begin() as session:
        second_point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id
                == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-01-002",
            )
        )
        assert second_point is not None
        second_stage = LearningStage(
            content_version_id=seeded_ids["content_version_id"],
            source_id="STG-01-2",
            stage_order=2,
            chapter_order=1,
            chapter="进程管理",
            difficulty_level="强化",
            objective="掌握上下文切换",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add(second_stage)
        session.flush()
        session.add_all(
            [
                LearningStageKnowledgePoint(
                    content_version_id=seeded_ids["content_version_id"],
                    stage_id=second_stage.id,
                    knowledge_point_id=second_point.id,
                    position=1,
                ),
                StageBlueprint(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="TB-01-2",
                    stage_id=second_stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=2,
                    available_question_count=1,
                    parameter_status="approved",
                ),
            ]
        )
        session.add(
            LayeredContent(
                content_version_id=seeded_ids["content_version_id"],
                source_id="CNT-408-002",
                knowledge_point_id=second_point.id,
                beginner_explanation="上下文切换用于保存和恢复执行现场。",
                reinforcement_explanation="切换会引入额外开销。",
                exam_extension="408学习者应能分析上下文切换开销。",
                review_status="approved",
            )
        )
    _activate_exam_408_binding(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = ["STG-01-1"]

    overview = client.get("/api/v1/learning/overview")
    response = client.get(
        "/api/v1/learning/exam-408",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert overview.status_code == 200
    assert "exam_408" not in overview.json()[0]["available_paths"]
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "exam_408_scope_incomplete"


def _activate_v19_408_facts(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id
                == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-01-001",
            )
        )
        assert point is not None
        session.add(
            LayeredContent(
                content_version_id=seeded_ids["content_version_id"],
                source_id="CNT-408-001",
                knowledge_point_id=point.id,
                beginner_explanation="进程可以先理解为正在运行的程序。",
                reinforcement_explanation="进程是资源分配的基本单位。",
                exam_extension="408学习者应比较进程与线程的时空开销。",
                review_status="approved",
            )
        )
        question = session.scalar(
            select(Question).where(
                Question.content_version_id == seeded_ids["content_version_id"],
                Question.source_id == "Q-0001",
            )
        )
        assert question is not None
        question.audience = "408考研;学有余力"
        course_question = session.scalar(
            select(Question).where(
                Question.content_version_id == seeded_ids["content_version_id"],
                Question.source_id == "Q-0002",
            )
        )
        assert course_question is not None
        course_question.audience = "课程巩固"


def test_v19_408_audience_never_opens_without_a_path_binding(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_v19_408_facts(database, seeded_ids)

    overview = client.get("/api/v1/learning/overview")
    assert overview.status_code == 200
    assert "exam_408" not in overview.json()[0]["available_paths"]

    review = client.get(
        "/api/v1/learning/exam-408",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert review.status_code == 409
    assert review.json()["detail"]["code"] == "exam_408_content_binding_unavailable"


def test_distinct_exam_408_binding_drives_overview_navigation_and_position(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_bytes = PNG_BYTES
    asset_relative_path = "knowledge/ch01/figure.png"
    asset_path = tmp_path / asset_relative_path
    asset_path.parent.mkdir(parents=True)
    asset_path.write_bytes(asset_bytes)
    wangdao = _create_distinct_exam_408_version(
        database,
        seeded_ids,
        asset_relative_path=asset_relative_path,
        asset_sha256=hashlib.sha256(asset_bytes).hexdigest(),
    )
    _bind_asset_root(database, wangdao["content_version_id"], tmp_path)
    client.app.state.settings.content_assets = tmp_path
    client.app.state.settings.exam_408_stage_source_ids = [
        wangdao["stage_source_id"]
    ]

    overview = client.get("/api/v1/learning/overview")
    assert overview.status_code == 200
    assert "exam_408" in overview.json()[0]["available_paths"]

    exam = client.get(
        "/api/v1/learning/exam-408",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert exam.status_code == 200
    assert exam.json()["content_version_id"] == wangdao["content_version_id"]
    assert exam.json()["stages"][0]["source_id"] == wangdao["stage_source_id"]
    assert exam.json()["stages"][0]["section_title"] == (
        "1.1 计算机系统层次结构"
    )

    roadmap = client.get(
        f"/api/v1/learning/stages/{wangdao['stage_source_id']}/roadmap",
        params={
            "course_id": seeded_ids["course_id"],
            "path_type": "exam_408",
        },
    )
    assert roadmap.status_code == 200
    assert roadmap.json()["content_version_id"] == wangdao["content_version_id"]
    assert roadmap.json()["course_path_binding_id"] == _exam_binding_id(
        database, seeded_ids["course_id"],
    )
    assert roadmap.json()["stage"]["source_id"] == wangdao["stage_source_id"]

    point = client.get(
        f"/api/v1/learning/knowledge-points/{wangdao['point_source_id']}",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": wangdao["stage_source_id"],
            "path_type": "exam_408",
        },
    )
    assert point.status_code == 200
    assert point.json()["content_version_id"] == wangdao["content_version_id"]
    assert [block["block_type"] for block in point.json()["teaching_blocks"]] == [
        "paragraph",
        "image",
    ]
    assert point.json()["teaching_blocks"][1]["asset_url"].startswith(
        f"/api/v1/learning/knowledge-points/{wangdao['point_source_id']}/assets/"
        "WD408-ASSET-KP-01-001"
    )

    position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": wangdao["content_version_id"],
            "path_type": "exam_408",
            "stage_source_id": wangdao["stage_source_id"],
            "knowledge_point_source_id": wangdao["point_source_id"],
            "client_event_id": "position:distinct-wangdao-version",
            "course_path_binding_id": _exam_binding_id(database, seeded_ids["course_id"]),
        },
    )
    assert position.status_code == 200
    assert position.json()["path_type"] == "exam_408"
    with database.session_factory.begin() as session:
        enrollment = session.scalar(
            select(Enrollment).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        assert enrollment is not None
        enrollment.learning_goal = "exam_408"

    resumed_overview = client.get("/api/v1/learning/overview")
    assert resumed_overview.status_code == 200
    resumed_course = resumed_overview.json()[0]
    assert resumed_course["selected_learning_goal"] == "exam_408"
    assert resumed_course["continue_target"]["path_type"] == "exam_408"
    assert "pathType=exam_408" in resumed_course["continue_target"]["url"]

    learning_session = client.post(
        "/api/v1/learning/sessions",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": wangdao["content_version_id"],
            "learning_path_id": position.json()["path_id"],
            "stage_source_id": wangdao["stage_source_id"],
        },
    )
    assert learning_session.status_code == 201
    assert (
        learning_session.json()["content_version_id"]
        == wangdao["content_version_id"]
    )

    assembled = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": learning_session.json()["id"],
            "stage_source_id": wangdao["stage_source_id"],
        },
    )
    assert assembled.status_code == 200
    assert assembled.json()["question_source_ids"] == [
        wangdao["question_source_id"]
    ]
    detail = client.get(
        f"/api/v1/learning/sessions/{learning_session.json()['id']}/"
        f"stage-attempts/{assembled.json()['stage_attempt_id']}"
    )
    assert detail.status_code == 200
    assert detail.json()["content_version_is_current"] is True
    history = client.get(
        "/api/v1/learning/history",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert history.status_code == 200
    exam_history = next(
        item
        for item in history.json()["attempts"]
        if item["path_type"] == "exam_408"
    )
    assert exam_history["content_version_id"] == wangdao["content_version_id"]
    assert exam_history["content_version_is_current"] is True

    attempted = client.post(
        f"/api/v1/learning/sessions/{learning_session.json()['id']}/attempts",
        json={
            "client_event_id": "attempt:distinct-wangdao-version",
            "stage_attempt_id": assembled.json()["stage_attempt_id"],
            "question_source_id": wangdao["question_source_id"],
            "response": "A",
        },
    )
    assert attempted.status_code == 201
    assert attempted.json()["correct"] is True

    evaluated = client.post(
        "/api/v1/stages/evaluate",
        json={
            "session_id": learning_session.json()["id"],
            "stage_attempt_id": assembled.json()["stage_attempt_id"],
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["passed"] is True

    with database.session_factory() as session:
        mastery = session.scalar(
            select(MasteryState).where(
                MasteryState.course_id == seeded_ids["course_id"],
                MasteryState.content_version_id == wangdao["content_version_id"],
                MasteryState.knowledge_point_source_id
                == wangdao["point_source_id"],
            )
        )
        assert mastery is not None
        assert mastery.evidence_count == 1


def test_inactive_course_blocks_exam_408_navigation_and_writes(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    wangdao = _create_distinct_exam_408_version(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = [
        wangdao["stage_source_id"]
    ]
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        assert course is not None
        course.status = "inactive"

    exam = client.get(
        "/api/v1/learning/exam-408",
        params={"course_id": seeded_ids["course_id"]},
    )
    point = client.get(
        f"/api/v1/learning/knowledge-points/{wangdao['point_source_id']}",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": wangdao["stage_source_id"],
            "path_type": "exam_408",
        },
    )
    position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": wangdao["content_version_id"],
            "path_type": "exam_408",
            "stage_source_id": wangdao["stage_source_id"],
            "knowledge_point_source_id": wangdao["point_source_id"],
            "client_event_id": "position:inactive-course",
        },
    )

    for response in (exam, point, position):
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "course_not_active"


def test_disabled_exam_408_binding_closes_existing_session_surfaces(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    wangdao = _create_distinct_exam_408_version(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = [
        wangdao["stage_source_id"]
    ]
    position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": wangdao["content_version_id"],
            "path_type": "exam_408",
            "stage_source_id": wangdao["stage_source_id"],
            "knowledge_point_source_id": wangdao["point_source_id"],
            "client_event_id": "position:disable-existing-408-session",
            "course_path_binding_id": _exam_binding_id(database, seeded_ids["course_id"]),
        },
    )
    assert position.status_code == 200
    learning_session = client.post(
        "/api/v1/learning/sessions",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": wangdao["content_version_id"],
            "learning_path_id": position.json()["path_id"],
            "stage_source_id": wangdao["stage_source_id"],
        },
    )
    assert learning_session.status_code == 201
    assembled = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": learning_session.json()["id"],
            "stage_source_id": wangdao["stage_source_id"],
        },
    )
    assert assembled.status_code == 200
    with database.session_factory.begin() as session:
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "exam_408",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding is not None
        binding.status = "retired"

    session_id = learning_session.json()["id"]
    stage_attempt_id = assembled.json()["stage_attempt_id"]
    responses = [
        client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{stage_attempt_id}"
        ),
        client.get(
            f"/api/v1/learning/sessions/{session_id}/stage-attempts/"
            f"{stage_attempt_id}/questions/{wangdao['question_source_id']}/"
            "assets/not-an-approved-asset/primary"
        ),
        client.post(
            "/api/v1/stages/assemble",
            json={
                "session_id": session_id,
                "stage_source_id": wangdao["stage_source_id"],
            },
        ),
        client.post(
            f"/api/v1/learning/sessions/{session_id}/attempts",
            json={
                "client_event_id": "attempt:disabled-existing-408-session",
                "stage_attempt_id": stage_attempt_id,
                "question_source_id": wangdao["question_source_id"],
                "response": "A",
            },
        ),
        client.post(
            "/api/v1/stages/evaluate",
            json={
                "session_id": session_id,
                "stage_attempt_id": stage_attempt_id,
            },
        ),
    ]

    for response in responses:
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == (
            "exam_408_content_binding_unavailable"
        )


def test_exam_408_teaching_blocks_are_ordered_filtered_and_image_only(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_relative_path = "knowledge/ch01/figure.png"
    asset_path = tmp_path / asset_relative_path
    asset_path.parent.mkdir(parents=True)
    asset_path.write_bytes(PNG_BYTES)
    wangdao = _create_distinct_exam_408_version(
        database,
        seeded_ids,
        asset_relative_path=asset_relative_path,
        asset_sha256=hashlib.sha256(PNG_BYTES).hexdigest(),
    )
    _bind_asset_root(database, wangdao["content_version_id"], tmp_path)
    client.app.state.settings.content_assets = tmp_path
    client.app.state.settings.exam_408_stage_source_ids = [
        wangdao["stage_source_id"]
    ]
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == wangdao["content_version_id"],
                KnowledgePoint.source_id == wangdao["point_source_id"],
            )
        )
        assert point is not None
        session.add_all(
            [
                TeachingContentBlock(
                    content_version_id=wangdao["content_version_id"],
                    source_id="WD408-BLK-01-001-004",
                    knowledge_point_id=point.id,
                    block_order=4,
                    block_type="summary",
                    text="本节小结。",
                    source_reference="印刷页1 · PDF物理页12",
                    review_status="approved",
                ),
                TeachingContentBlock(
                    content_version_id=wangdao["content_version_id"],
                    source_id="WD408-BLK-01-001-003",
                    knowledge_point_id=point.id,
                    block_order=3,
                    block_type="paragraph",
                    text="非图片块即使误填资产 ID 也不能生成图片 URL。",
                    asset_source_id="WD408-ASSET-KP-01-001",
                    source_reference="印刷页1 · PDF物理页12",
                    review_status="approved",
                ),
                TeachingContentBlock(
                    content_version_id=wangdao["content_version_id"],
                    source_id="WD408-BLK-01-001-005",
                    knowledge_point_id=point.id,
                    block_order=5,
                    block_type="warning",
                    text="待审核内容不可见。",
                    source_reference="印刷页1 · PDF物理页12",
                    review_status="pending",
                ),
            ]
        )

    response = client.get(
        f"/api/v1/learning/knowledge-points/{wangdao['point_source_id']}",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": wangdao["stage_source_id"],
            "path_type": "exam_408",
        },
    )

    assert response.status_code == 200
    blocks = response.json()["teaching_blocks"]
    assert [block["block_order"] for block in blocks] == [1, 2, 3, 4]
    assert blocks[1]["block_type"] == "image"
    assert blocks[1]["asset_url"] is not None
    assert blocks[2]["block_type"] == "paragraph"
    assert blocks[2]["asset_source_id"] == "WD408-ASSET-KP-01-001"
    assert blocks[2]["asset_url"] is None


def test_exam_408_point_returns_only_verified_true_exam_questions(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    original = _create_distinct_exam_408_version(database, seeded_ids)
    prompt = "下列关于线程共享资源的叙述中，正确的是( )。"
    options = {
        "A": "共享地址空间",
        "B": "共享每个线程的栈指针",
        "C": "共享每个线程的程序计数器",
        "D": "共享每个线程的寄存器现场",
    }
    canonical_payload = {
        "year": 2024,
        "exam_question_number": 28,
        "prompt": prompt,
        "options": options,
        "standard_answer": "A",
    }
    question_sha256 = hashlib.sha256(
        json.dumps(
            canonical_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    sources = [
        {
            "publisher": "公开试卷站甲",
            "url": "https://exam-a.example/2024/28",
            "accessed_at": "2026-08-29",
            "content_sha256": question_sha256,
        },
        {
            "publisher": "公开试卷站乙",
            "url": "https://exam-b.example/2024/28",
            "accessed_at": "2026-08-29",
            "content_sha256": question_sha256,
        },
    ]
    original_explanation = {
        "answer_logic": "同一进程的线程共享进程地址空间。",
        "decision_rule": "进程级资源共享，线程现场私有。",
        "option_analysis": {
            "A": "正确。",
            "B": "栈指针私有。",
            "C": "程序计数器私有。",
            "D": "寄存器现场私有。",
        },
    }
    transfer = {
        "prompt": "同一进程的两个线程通常共享什么?",
        "options": {
            "A": "全局变量",
            "B": "各自的程序计数器",
            "C": "各自的栈指针",
            "D": "各自的寄存器现场",
        },
        "standard_answer": "A",
        "explanation": "全局变量位于进程共享地址空间。",
    }
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == original["content_version_id"],
                KnowledgePoint.source_id == original["point_source_id"],
            )
        )
        assert point is not None
        verified = Question(
            content_version_id=original["content_version_id"],
            source_id="OS408-PT-Q-TRUE-2024-28",
            source_type="公开统考真题",
            chapter="进程与线程",
            learning_unit="线程的资源共享",
            question_type="single_choice",
            difficulty="核心",
            audience="408考研",
            prompt=prompt,
            options=options,
            standard_answer="A",
            explanation="同一进程的线程共享地址空间。",
            review_status="approved",
            raw_data={
                "真题核验状态": "verified",
                "真题年份": 2024,
                "真题题号": 28,
                "真题内容SHA256": question_sha256,
                "核验来源JSON": sources,
                "解析原创声明": "original",
                "原创解析JSON": original_explanation,
                "原创迁移题JSON": transfer,
                "能力标签JSON": ["线程资源共享"],
            },
        )
        quarantined = Question(
            content_version_id=original["content_version_id"],
            source_id="OS408-PT-Q-TRUE-2024-99",
            source_type="公开统考真题",
            chapter="进程与线程",
            learning_unit="线程的资源共享",
            question_type="single_choice",
            difficulty="核心",
            audience="408考研",
            prompt="证据尚未对齐的候选题不应显示。",
            options={"A": "一", "B": "二", "C": "三", "D": "四"},
            standard_answer="A",
            explanation="隔离内容。",
            review_status="approved",
            raw_data={
                "真题核验状态": "quarantined",
                "隔离原因": "题号尚未双源对齐",
            },
        )
        session.add_all([verified, quarantined])
        session.flush()
        session.add_all(
            [
                QuestionKnowledgePoint(
                    question_id=verified.id,
                    knowledge_point_id=point.id,
                    is_primary=True,
                    weight=1.0,
                ),
                QuestionKnowledgePoint(
                    question_id=quarantined.id,
                    knowledge_point_id=point.id,
                    is_primary=True,
                    weight=1.0,
                ),
            ]
        )

    client.app.state.settings.exam_408_stage_source_ids = [
        original["stage_source_id"]
    ]
    response = client.get(
        f"/api/v1/learning/knowledge-points/{original['point_source_id']}",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": original["stage_source_id"],
            "path_type": "exam_408",
        },
    )

    assert response.status_code == 200
    questions = response.json()["past_exam_questions"]
    assert len(questions) == 1
    assert questions[0] == {
        "review_positions": [],
        "source_id": "OS408-PT-Q-TRUE-2024-28",
        "year": 2024,
        "exam_question_number": 28,
        "question_type": "single_choice",
        "answer_verification_status": "verified",
        "answer_candidates": [],
        "provenance_kind": "public_sources",
        "material_sources": [],
        "prompt_blocks": [],
        "subquestions": [],
        "version_note": None,
        "prompt": prompt,
        "options": options,
        "standard_answer": "A",
        "capability_tags": ["线程资源共享"],
        "question_sha256": question_sha256,
        "verification_sources": sources,
        "original_explanation": original_explanation,
        "original_transfer_question": transfer,
    }


def test_exam_408_shows_extension_and_uses_408_question_pool(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_v19_408_facts(database, seeded_ids)
    _activate_exam_408_binding(database, seeded_ids)

    beginner_point = client.get(
        "/api/v1/learning/knowledge-points/KP-01-001",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert beginner_point.status_code == 200
    assert beginner_point.json()["exam_extension"] is None

    exam_point = client.get(
        "/api/v1/learning/knowledge-points/KP-01-001",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
            "path_type": "exam_408",
        },
    )
    assert exam_point.status_code == 200
    assert exam_point.json()["exam_extension"] == (
        "408学习者应比较进程与线程的时空开销。"
    )


def test_exam_408_assembles_only_408_audience_questions(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_v19_408_facts(database, seeded_ids)
    _activate_exam_408_binding(database, seeded_ids)

    position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
            "path_type": "exam_408",
            "stage_source_id": "STG-01-1",
            "knowledge_point_source_id": "KP-01-001",
            "client_event_id": "position:exam-408-from-v19",
            "course_path_binding_id": _exam_binding_id(database, seeded_ids["course_id"]),
        },
    )
    assert position.status_code == 200
    path_id = position.json()["path_id"]

    session_response = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "learning_path_id": path_id,
            "stage_source_id": "STG-01-1",
        },
    )
    assert session_response.status_code == 201
    assembled = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": session_response.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert assembled.status_code == 200
    assert assembled.json()["question_source_ids"] == ["Q-0001"]


def test_beginner_assemble_excludes_408_only_questions(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_v19_408_facts(database, seeded_ids)
    _activate_exam_408_binding(database, seeded_ids)

    beginner_session = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert beginner_session.status_code == 201
    beginner_assembled = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": beginner_session.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert beginner_assembled.status_code == 200
    assert beginner_assembled.json()["question_source_ids"] == ["Q-0002"]


def test_exam_408_and_beginner_assemble_same_stage_with_separate_budgets(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _activate_v19_408_facts(database, seeded_ids)
    _activate_exam_408_binding(database, seeded_ids)

    exam_position = client.put(
        "/api/v1/learning/position",
        json={
            "course_id": seeded_ids["course_id"],
            "content_version_id": seeded_ids["content_version_id"],
            "path_type": "exam_408",
            "stage_source_id": "STG-01-1",
            "knowledge_point_source_id": "KP-01-001",
            "client_event_id": "position:exam-408-separate-budget",
            "course_path_binding_id": _exam_binding_id(database, seeded_ids["course_id"]),
        },
    )
    assert exam_position.status_code == 200
    exam_session = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "learning_path_id": exam_position.json()["path_id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert exam_session.status_code == 201
    exam_assembled = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": exam_session.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert exam_assembled.status_code == 200
    assert exam_assembled.json()["attempt_number"] == 1
    assert exam_assembled.json()["question_source_ids"] == ["Q-0001"]

    overview = client.get("/api/v1/learning/overview")
    assert overview.status_code == 200
    beginner_stage = next(
        stage
        for stage in overview.json()[0]["stages"]
        if stage["source_id"] == "STG-01-1"
    )
    assert beginner_stage["attempts_used"] == 0

    beginner_session = client.post(
        "/api/v1/learning/sessions",
        json={**seeded_ids, "stage_source_id": "STG-01-1"},
    )
    assert beginner_session.status_code == 201
    beginner_assembled = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": beginner_session.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert beginner_assembled.status_code == 200
    assert beginner_assembled.json()["attempt_number"] == 1
    assert beginner_assembled.json()["question_source_ids"] == ["Q-0002"]

    duplicate_exam = client.post(
        "/api/v1/stages/assemble",
        json={
            "session_id": exam_session.json()["id"],
            "stage_source_id": "STG-01-1",
        },
    )
    assert duplicate_exam.status_code == 409
    assert duplicate_exam.json()["detail"]["code"] == "stage_attempt_in_progress"
