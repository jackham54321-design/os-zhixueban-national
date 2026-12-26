from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentVersion,
    Course,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    KnowledgeRelation,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
    StageBlueprint,
    TeachingContentBlock,
)
from os_agent_system.modules.content.validator import sha256_asset_tree
from os_agent_system.modules.learning.models import (
    LearningPath,
    LearningSession,
    StageAttempt,
)
from os_agent_system.modules.pilot.models import PilotConsentEvent

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _fixture_user_id(database: Database, course_id: str) -> str:
    with database.session_factory() as session:
        user_id = session.scalar(
            select(Enrollment.user_id).where(Enrollment.course_id == course_id)
        )
    assert user_id is not None
    return user_id


def _add_neighbor_stage(database: Database, content_version_id: str) -> None:
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-99-001")
        )
        assert point is not None
        stage = LearningStage(
            content_version_id=content_version_id,
            source_id="STG-01-2",
            stage_order=2,
            chapter_order=1,
            chapter="进程管理",
            difficulty_level="核心",
            objective="继续学习进程管理",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add(stage)
        session.flush()
        session.add_all(
            [
                LearningStageKnowledgePoint(
                    content_version_id=content_version_id,
                    stage_id=stage.id,
                    knowledge_point_id=point.id,
                    position=1,
                ),
                StageBlueprint(
                    content_version_id=content_version_id,
                    source_id="TB-01-2",
                    stage_id=stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=1,
                    available_question_count=1,
                    parameter_status="approved",
                ),
            ]
        )


def _add_out_of_scope_stage(database: Database, content_version_id: str) -> None:
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-99-001")
        )
        assert point is not None
        stage = LearningStage(
            content_version_id=content_version_id,
            source_id="STG-99-1",
            stage_order=99,
            chapter_order=99,
            chapter="范围外章节",
            difficulty_level="基础",
            objective="不应出现在当前两章原型",
            pass_condition="得分达到 80%",
            failure_action="进入补弱",
            parameter_status="approved",
        )
        session.add(stage)
        session.flush()
        session.add_all(
            [
                LearningStageKnowledgePoint(
                    content_version_id=content_version_id,
                    stage_id=stage.id,
                    knowledge_point_id=point.id,
                    position=1,
                ),
                StageBlueprint(
                    content_version_id=content_version_id,
                    source_id="TB-99-1",
                    stage_id=stage.id,
                    question_count=1,
                    pass_line=0.8,
                    retest_opportunities=1,
                    available_question_count=1,
                    parameter_status="approved",
                ),
            ]
        )


def test_overview_and_routes_only_expose_configured_beginner_stages(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_neighbor_stage(database, seeded_ids["content_version_id"])
    _add_out_of_scope_stage(database, seeded_ids["content_version_id"])

    response = client.get("/api/v1/learning/overview")

    assert response.status_code == 200
    assert [
        stage["source_id"] for stage in response.json()[0]["stages"]
    ] == ["STG-01-1", "STG-01-2"]
    assert [chapter["chapter"] for chapter in response.json()[0]["chapters"]] == [
        "进程管理"
    ]

    hidden = client.get(
        "/api/v1/learning/stages/STG-99-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )
    assert hidden.status_code == 404
    assert hidden.json()["detail"]["code"] == "stage_not_found"

    hidden_session = client.post(
        "/api/v1/learning/sessions",
        json={
            **seeded_ids,
            "stage_source_id": "STG-99-1",
        },
    )
    assert hidden_session.status_code == 404
    assert hidden_session.json()["detail"]["code"] == "stage_not_found"


def test_stage_roadmap_returns_only_authorized_navigation_content(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _add_neighbor_stage(database, seeded_ids["content_version_id"])

    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ordered_source_ids"] == ["KP-01-001", "KP-01-002"]
    assert body["algorithm_version"] == "roadmap-v1"
    assert body["stage"]["retests_remaining"] == 2
    assert body["previous_stage"] is None
    assert body["next_stage"]["source_id"] == "STG-01-2"
    assert "standard_answer" not in response.text
    assert "explanation" not in response.text

    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(LearningSession)) == 0
        assert session.scalar(select(func.count()).select_from(StageAttempt)) == 0


def test_stage_roadmap_uses_course_pointer_after_a_version_rollback(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    """Navigation follows the course pointer, not the newest readable version."""
    with database.session_factory.begin() as session:
        course = session.get(Course, seeded_ids["course_id"])
        assert course is not None
        newer_version = ContentVersion(
            label="navigation-newer-version",
            workbook_sha256="e" * 64,
            assets_sha256="f" * 64,
            source_workbook="/fixture/navigation-newer.xlsx",
            source_assets="/fixture/navigation-newer-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(newer_version)
        session.flush()
        # This represents a rollback: the newer version remains readable
        # for historic records, while the course points students back to v1.
        course.current_content_version_id = seeded_ids["content_version_id"]

    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    assert response.json()["stage"]["source_id"] == "STG-01-1"


def test_stage_roadmap_exposes_contiguous_student_route_positions(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        points = {
            point.source_id: point
            for point in session.scalars(
                select(KnowledgePoint).where(
                    KnowledgePoint.source_id.in_(("KP-01-001", "KP-01-002"))
                )
            )
        }
        session.add(
            KnowledgeRelation(
                content_version_id=seeded_ids["content_version_id"],
                source_id="REL-REORDER",
                from_knowledge_point_id=points["KP-01-002"].id,
                to_knowledge_point_id=points["KP-01-001"].id,
                relation_type="前置于",
                review_status="approved",
            )
        )

    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 200
    body = response.json()
    points = [point for segment in body["segments"] for point in segment["points"]]
    assert [point["source_id"] for point in points] == ["KP-01-002", "KP-01-001"]
    assert [point["position"] for point in points] == [1, 2]


def test_knowledge_point_returns_stage_relative_neighbors(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.get(
        "/api/v1/learning/knowledge-points/KP-01-002",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    assert response.json()["previous_point"]["source_id"] == "KP-01-001"
    assert response.json()["next_point"] is None


def test_knowledge_point_does_not_compare_json_columns_for_stage_scope(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    def reject_postgresql_incompatible_distinct(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        if "SELECT DISTINCT knowledge_points" in statement:
            raise AssertionError(
                "PostgreSQL cannot apply full-row DISTINCT to JSON columns"
            )

    event.listen(
        database.engine,
        "before_cursor_execute",
        reject_postgresql_incompatible_distinct,
    )
    try:
        response = client.get(
            "/api/v1/learning/knowledge-points/KP-01-002",
            params={
                "course_id": seeded_ids["course_id"],
                "stage_source_id": "STG-01-1",
            },
        )
    finally:
        event.remove(
            database.engine,
            "before_cursor_execute",
            reject_postgresql_incompatible_distinct,
        )

    assert response.status_code == 200


def test_knowledge_point_explains_recommended_learning_predecessor(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        points = {
            point.source_id: point
            for point in session.scalars(
                select(KnowledgePoint).where(
                    KnowledgePoint.source_id.in_(("KP-01-001", "KP-01-002"))
                )
            )
        }
        points["KP-01-001"].name = "进程的定义"
        points["KP-01-002"].name = "进程的特征"

    response = client.get(
        "/api/v1/learning/knowledge-points/KP-01-002",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    assert response.json()["learning_order"] == {
        "required_predecessors": [],
        "recommended_predecessor": {
            "source_id": "KP-01-001",
            "name": "进程的定义",
        },
    }


def test_knowledge_point_explains_required_learning_predecessors(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        points = {
            point.source_id: point
            for point in session.scalars(
                select(KnowledgePoint).where(
                    KnowledgePoint.source_id.in_(("KP-01-001", "KP-01-002"))
                )
            )
        }
        points["KP-01-001"].name = "进程的定义"
        points["KP-01-002"].name = "进程的特征"
        session.add(
            KnowledgeRelation(
                content_version_id=seeded_ids["content_version_id"],
                source_id="REL-PROCESS-DEFINITION-BEFORE-FEATURES",
                from_knowledge_point_id=points["KP-01-001"].id,
                to_knowledge_point_id=points["KP-01-002"].id,
                relation_type="前置于",
                review_status="approved",
            )
        )

    response = client.get(
        "/api/v1/learning/knowledge-points/KP-01-002",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    assert response.json()["learning_order"] == {
        "required_predecessors": [
            {
                "source_id": "KP-01-001",
                "name": "进程的定义",
            }
        ],
        "recommended_predecessor": None,
    }


def test_knowledge_point_returns_structured_learning_target(
    client: TestClient,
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
        point.learning_objective = "能解释进程的核心含义，并判断一个典型场景。"
        point.mastery_requirement = "掌握"
        point.teaching_scope = "本校课程核心"

    response = client.get(
        "/api/v1/learning/knowledge-points/KP-01-001",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["learning_objective"] == (
        "能解释进程的核心含义，并判断一个典型场景。"
    )
    assert body["mastery_requirement"] == "掌握"
    assert body["teaching_scope"] == "本校课程核心"


def test_knowledge_point_returns_normative_aliases(
    client: TestClient,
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
        point.aliases = ["PCB", "Process Control Block"]

    response = client.get(
        "/api/v1/learning/knowledge-points/KP-01-001",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    assert response.json()["aliases"] == ["PCB", "Process Control Block"]


def test_knowledge_point_returns_only_approved_versioned_layered_content(
    client: TestClient,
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
        point.raw_data = {
            "来源文件": "/private/course/OS2第二章 进程的描述与控制.txt",
            "来源位置": "2.1，文本第4行",
        }
        session.add_all(
            [
                LayeredContent(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="CNT-00-PENDING",
                    knowledge_point_id=point.id,
                    beginner_explanation="这段尚未通过审核，不应返回。",
                    reinforcement_explanation="这段课程巩固内容也不应返回。",
                    review_status="pending",
                ),
                LayeredContent(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="CNT-01-APPROVED",
                    knowledge_point_id=point.id,
                    beginner_explanation="进程可以先理解为正在运行中的程序。",
                    reinforcement_explanation=(
                        "课程中还要比较顺序执行与并发执行的差异。"
                    ),
                    review_status="approved",
                ),
            ]
        )

    response = client.get(
        "/api/v1/learning/knowledge-points/KP-01-001",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["beginner_explanation"] == "进程可以先理解为正在运行中的程序。"
    assert body["reinforcement_explanation"] == (
        "课程中还要比较顺序执行与并发执行的差异。"
    )
    assert body["content_version_label"] == "test-v1"
    assert body["source_reference"] == (
        "OS2第二章 进程的描述与控制 · 2.1，文本第4行"
    )
    assert "/private/course" not in response.text
    assert "尚未通过审核" not in response.text
    assert "课程巩固内容也不应返回" not in response.text


def test_knowledge_point_keeps_approved_reinforcement_when_beginner_layer_is_missing(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id
                == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-01-002",
            )
        )
        assert point is not None
        session.add(
            LayeredContent(
                content_version_id=seeded_ids["content_version_id"],
                source_id="CNT-02-REINFORCEMENT-ONLY",
                knowledge_point_id=point.id,
                beginner_explanation=None,
                reinforcement_explanation="这一层使用课程语言继续巩固概念。",
                review_status="approved",
            )
        )

    response = client.get(
        "/api/v1/learning/knowledge-points/KP-01-002",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["beginner_explanation"] is None
    assert body["reinforcement_explanation"] == (
        "这一层使用课程语言继续巩固概念。"
    )


def test_beginner_navigation_returns_approved_teaching_blocks_and_assets(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_root = tmp_path / "assets"
    asset_relative_path = "knowledge/beginner/process.png"
    asset_path = asset_root / asset_relative_path
    asset_path.parent.mkdir(parents=True)
    asset_path.write_bytes(PNG_BYTES)
    asset_sha256 = hashlib.sha256(PNG_BYTES).hexdigest()

    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-01-001",
            )
        )
        assert version is not None
        assert point is not None
        version.assets_sha256 = sha256_asset_tree(asset_root)[0]
        session.add_all(
            [
                ContentAsset(
                    content_version_id=version.id,
                    source_id="BEGIN-ASSET-PROCESS",
                    asset_scope="knowledge_point",
                    knowledge_point_source_id=point.source_id,
                    asset_type="diagram",
                    primary_relative_path=asset_relative_path,
                    hash_manifest=asset_sha256,
                    review_status="approved",
                ),
                TeachingContentBlock(
                    content_version_id=version.id,
                    source_id="BEGIN-BLOCK-PROCESS-IMAGE",
                    knowledge_point_id=point.id,
                    block_order=1,
                    block_type="image",
                    title="程序与进程",
                    asset_source_id="BEGIN-ASSET-PROCESS",
                    source_reference="原创初学者试点 · 第1课",
                    review_status="approved",
                ),
                TeachingContentBlock(
                    content_version_id=version.id,
                    source_id="BEGIN-BLOCK-PROCESS-PENDING",
                    knowledge_point_id=point.id,
                    block_order=2,
                    block_type="paragraph",
                    text="这段待审核内容不能展示。",
                    source_reference="原创初学者试点 · 第1课",
                    review_status="pending",
                ),
            ]
        )

    client.app.state.settings.content_assets = asset_root
    response = client.get(
        "/api/v1/learning/knowledge-points/KP-01-001",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
            "path_type": "beginner",
        },
    )

    assert response.status_code == 200
    blocks = response.json()["teaching_blocks"]
    assert [block["source_id"] for block in blocks] == [
        "BEGIN-BLOCK-PROCESS-IMAGE"
    ]
    asset_url = blocks[0]["asset_url"]
    assert asset_url is not None
    assert "path_type=beginner" in asset_url
    assert "待审核" not in response.text

    asset_response = client.get(asset_url)
    assert asset_response.status_code == 200, asset_response.text
    assert asset_response.content == PNG_BYTES
    assert asset_response.headers["content-type"] == "image/png"
    assert asset_response.headers["etag"] == f'"{asset_sha256}"'


def test_knowledge_point_returns_only_approved_confusable_relations_in_both_directions(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        process = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id
                == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-01-001",
            )
        )
        thread = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id
                == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-01-002",
            )
        )
        out_of_scope = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id
                == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-99-001",
            )
        )
        assert process is not None
        assert thread is not None
        assert out_of_scope is not None
        content_version = session.get(
            ContentVersion, seeded_ids["content_version_id"]
        )
        assert content_version is not None
        content_version.workbook_sha256 = (
            "7238b5ebc676b0269414e3ff2b8c83e05074c4fa4a0f108ea1007de26e2e57a8"
        )
        process.source_id = "KP-02-039"
        thread.source_id = "KP-02-043"
        process.name = "进程"
        thread.name = "线程"
        out_of_scope.name = "范围外概念"
        session.add_all(
            [
                KnowledgeRelation(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="REL-0306",
                    from_knowledge_point_id=process.id,
                    to_knowledge_point_id=thread.id,
                    relation_type="易混淆",
                    description="教学时应比较对象、条件和作用。",
                    review_status="approved",
                ),
                KnowledgeRelation(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="REL-CONFUSABLE-PENDING",
                    from_knowledge_point_id=process.id,
                    to_knowledge_point_id=thread.id,
                    relation_type="易混淆",
                    description="这条待核验说明不能展示。",
                    review_status="pending",
                ),
                KnowledgeRelation(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="REL-FORMAL-APPROVED",
                    from_knowledge_point_id=process.id,
                    to_knowledge_point_id=thread.id,
                    relation_type="前置于",
                    description="这条主学习顺序不属于易混淆提醒。",
                    review_status="approved",
                ),
                KnowledgeRelation(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="REL-OUT-OF-SCOPE-APPROVED",
                    from_knowledge_point_id=process.id,
                    to_knowledge_point_id=out_of_scope.id,
                    relation_type="易混淆",
                    description="范围外关系不能越过当前原型边界展示。",
                    review_status="approved",
                ),
            ]
        )

    process_response = client.get(
        "/api/v1/learning/knowledge-points/KP-02-039",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )
    thread_response = client.get(
        "/api/v1/learning/knowledge-points/KP-02-043",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert process_response.status_code == 200
    assert thread_response.status_code == 200
    assert process_response.json()["confusable_points"] == [
        {
            "source_id": "KP-02-043",
            "relation_source_id": "REL-0306",
            "name": "线程",
            "core_difference": (
                "进程主要是资源拥有与保护的单位\uFF1B线程主要是处理机调度"
                "和执行的单位。同一进程中的线程共享该进程的大部分资源。"
            ),
            "current_point_explanation": (
                "进程拥有独立地址空间及文件、设备等资源，系统用 PCB 描述和管理它。"
            ),
            "counterpart_explanation": (
                "线程保留独立执行所需的程序计数器、寄存器和栈，"
                "但通常共享所属进程的地址空间和资源。"
            ),
            "judgment_tip": (
                "题干强调地址空间、资源归属或进程间隔离时看进程\uFF1B"
                "强调同一进程内并发、调度或较小切换开销时看线程。"
            ),
            "source_reference": "课程资料\uFF1AOS2 第二章第 967—1010 行",
            "comparison_version": "2026-08-03-confusable-v1",
        }
    ]
    assert thread_response.json()["confusable_points"] == [
        {
            "source_id": "KP-02-039",
            "relation_source_id": "REL-0306",
            "name": "进程",
            "core_difference": (
                "进程主要是资源拥有与保护的单位\uFF1B线程主要是处理机调度"
                "和执行的单位。同一进程中的线程共享该进程的大部分资源。"
            ),
            "current_point_explanation": (
                "线程保留独立执行所需的程序计数器、寄存器和栈，"
                "但通常共享所属进程的地址空间和资源。"
            ),
            "counterpart_explanation": (
                "进程拥有独立地址空间及文件、设备等资源，系统用 PCB 描述和管理它。"
            ),
            "judgment_tip": (
                "题干强调地址空间、资源归属或进程间隔离时看进程\uFF1B"
                "强调同一进程内并发、调度或较小切换开销时看线程。"
            ),
            "source_reference": "课程资料\uFF1AOS2 第二章第 967—1010 行",
            "comparison_version": "2026-08-03-confusable-v1",
        }
    ]
    assert "待核验" not in process_response.text
    assert "主学习顺序" not in process_response.text
    assert "范围外" not in process_response.text


def test_overview_continue_target_comes_from_the_server_side_beginner_path(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    with database.session_factory.begin() as session:
        binding_id = session.scalar(
            select(CoursePathContentBinding.id).where(
                CoursePathContentBinding.course_id == seeded_ids["course_id"],
                CoursePathContentBinding.path_type == "course_current",
                CoursePathContentBinding.status == "active",
            )
        )
        assert binding_id is not None
        session.add(
            LearningPath(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=seeded_ids["content_version_id"],
                course_path_binding_id=binding_id,
                path_type="beginner",
                current_stage_source_id="STG-01-1",
                current_knowledge_point_source_id="KP-01-002",
                last_position={"url": "/learn/points/KP-01-002"},
            )
        )

    response = client.get("/api/v1/learning/overview")

    assert response.status_code == 200
    assert response.json()[0]["continue_target"] == {
        "path_type": "beginner",
        "stage_source_id": "STG-01-1",
        "knowledge_point_source_id": "KP-01-002",
        "url": "/learn/points/KP-01-002",
    }
    roadmap = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )
    point_states = {
        point["source_id"]: point["learning_state"]
        for segment in roadmap.json()["segments"]
        for point in segment["points"]
    }
    assert point_states == {
        "KP-01-001": "not_started",
        "KP-01-002": "current",
    }


def test_navigation_requires_authentication(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
        headers={"Authorization": ""},
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "authentication_required"


def test_navigation_rejects_withdrawn_consent(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        session.execute(delete(PilotConsentEvent))

    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "pilot_consent_required"


def test_navigation_rejects_a_course_outside_the_token_scope(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _fixture_user_id(database, seeded_ids["course_id"])
    with database.session_factory.begin() as session:
        other_course = Course(code="OS-OTHER", title="其他操作系统课程")
        session.add(other_course)
        session.flush()
        session.add(Enrollment(user_id=user_id, course_id=other_course.id))
        other_course_id = other_course.id

    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": other_course_id},
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "role_scope_required"


def test_navigation_rejects_when_no_published_version_is_available(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, seeded_ids["content_version_id"])
        assert version is not None
        version.status = "approved"

    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "content_version_not_published"


def test_knowledge_point_must_belong_to_the_requested_stage(
    client: TestClient,
    seeded_ids: dict[str, str],
) -> None:
    response = client.get(
        "/api/v1/learning/knowledge-points/KP-99-001",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": "STG-01-1",
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "point_not_in_stage"


def test_formal_relation_cycle_returns_a_safe_conflict(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    with database.session_factory.begin() as session:
        points = {
            point.source_id: point
            for point in session.scalars(
                select(KnowledgePoint).where(
                    KnowledgePoint.source_id.in_(("KP-01-001", "KP-01-002"))
                )
            )
        }
        session.add_all(
            [
                KnowledgeRelation(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="REL-CYCLE-1",
                    from_knowledge_point_id=points["KP-01-001"].id,
                    to_knowledge_point_id=points["KP-01-002"].id,
                    relation_type="前置于",
                    review_status="approved",
                ),
                KnowledgeRelation(
                    content_version_id=seeded_ids["content_version_id"],
                    source_id="REL-CYCLE-2",
                    from_knowledge_point_id=points["KP-01-002"].id,
                    to_knowledge_point_id=points["KP-01-001"].id,
                    relation_type="学习先于",
                    review_status="approved",
                ),
            ]
        )

    response = client.get(
        "/api/v1/learning/stages/STG-01-1/roadmap",
        params={"course_id": seeded_ids["course_id"]},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == {
        "code": "formal_relation_cycle",
        "stage_source_id": "STG-01-1",
    }
