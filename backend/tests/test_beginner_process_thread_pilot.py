from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.importer import stage_content_package
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentVersion,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    LearningStage,
    LearningStageKnowledgePoint,
    Question,
    QuestionGovernance,
    QuestionKnowledgePoint,
    TeachingContentBlock,
)
from os_agent_system.modules.content.validator import validate_content_package
from os_agent_system.modules.learning.navigation import (
    load_knowledge_point_navigation,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_WORKBOOK = Path(
    "/Users/learner/Projects/KG/outputs/20260730-os-agent-retest-policy/"
    "操作系统课程智能体_教师审批修订版_v1.9.xlsx"
)
EXPECTED_SOURCE_SHA256 = (
    "7238b5ebc676b0269414e3ff2b8c83e05074c4fa4a0f108ea1007de26e2e57a8"
)
CANDIDATE_ROOT = (
    PROJECT_ROOT / "outputs/20260830-beginner-process-thread-pilot"
)
CANDIDATE_WORKBOOK = (
    CANDIDATE_ROOT / "操作系统课程智能体_初学者进程与线程试点.xlsx"
)
CANDIDATE_ASSETS = CANDIDATE_ROOT / "assets"

LESSON_IDS = [
    "KP-02-039",
    "KP-02-040",
    "KP-02-041",
    "KP-02-010",
    "KP-02-026",
    "KP-02-043",
]
STAGE_LESSON_IDS = {
    "STG-02-1": LESSON_IDS[:3],
    "STG-02-2": LESSON_IDS[3:],
}
SCHOOL_FINAL_IDS = {
    "Q-0399",
    "Q-0403",
    "Q-0419",
    "Q-0446",
    "Q-0447",
    "Q-0448",
}
OUT_OF_SCOPE_SCHOOL_FINAL_IDS = {"Q-0383", "Q-0393", "Q-0450", "Q-0465"}
FORBIDDEN_STUDENT_TERMS = (
    "王道",
    "wangdao",
    "wd408",
    "内容版本 v1.9",
    "来源\uff1aos",
    "来源: os",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()[:24]
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def _rows_by_header(workbook_path: Path, sheet_name: str) -> list[dict[str, object]]:
    workbook = load_workbook(workbook_path, read_only=True, data_only=False)
    worksheet = workbook[sheet_name]
    iterator = worksheet.iter_rows(values_only=True)
    headers = [str(value or "").strip() for value in next(iterator)]
    return [
        dict(zip(headers, row, strict=True))
        for row in iterator
        if any(value not in (None, "") for value in row)
    ]


def _split_ids(value: object) -> list[str]:
    if value in (None, ""):
        return []
    return [
        item.strip()
        for item in re.split(r"[\uff0c,\uff1b;]", str(value))
        if item.strip()
    ]


def test_beginner_process_thread_pilot_package_contract() -> None:
    assert CANDIDATE_WORKBOOK.exists(), (
        "candidate workbook must be generated before this contract can pass"
    )
    assert CANDIDATE_ASSETS.is_dir()
    assert _sha256(SOURCE_WORKBOOK) == EXPECTED_SOURCE_SHA256

    stages = {
        str(row["阶段ID"]): row
        for row in _rows_by_header(CANDIDATE_WORKBOOK, "学习阶段")
    }
    for stage_id, expected_ids in STAGE_LESSON_IDS.items():
        assert _split_ids(stages[stage_id]["知识点ID清单"]) == expected_ids
        assert int(stages[stage_id]["知识点数量"]) == 3

    blocks = _rows_by_header(CANDIDATE_WORKBOOK, "教学内容块")
    pilot_blocks = [row for row in blocks if row["知识点ID"] in LESSON_IDS]
    assert {str(row["知识点ID"]) for row in pilot_blocks} == set(LESSON_IDS)
    checkpoints = []
    student_visible_text: list[str] = []
    for row in pilot_blocks:
        payload = json.loads(str(row["结构化载荷"])) if row["结构化载荷"] else {}
        student_visible_text.append(json.dumps(payload, ensure_ascii=False))
        if payload.get("kind") == "checkpoint":
            checkpoints.append(payload)
    assert len(checkpoints) == 12
    assert all(payload.get("answer") for payload in checkpoints)

    rendered_text = "\n".join(student_visible_text).lower()
    assert not [term for term in FORBIDDEN_STUDENT_TERMS if term in rendered_text]

    questions = {
        str(row["题目ID"]): row
        for row in _rows_by_header(CANDIDATE_WORKBOOK, "题库")
    }
    original_ids = {
        question_id
        for question_id, row in questions.items()
        if question_id.startswith("Q-BEGIN-PT-")
        and row["来源类型"] == "原创初学者练习"
    }
    assert original_ids == {
        f"Q-BEGIN-PT-{index:03d}" for index in range(1, 19)
    }

    governance = {
        str(row["题目ID"]): row
        for row in _rows_by_header(CANDIDATE_WORKBOOK, "题目治理")
    }
    assert {
        question_id
        for question_id in SCHOOL_FINAL_IDS
        if governance[question_id]["默认组卷资格"] == "是"
    } == SCHOOL_FINAL_IDS
    assert governance["Q-0393"]["默认组卷资格"] == "否"
    assert all(
        governance[question_id]["默认组卷资格"] == "是"
        for question_id in original_ids
    )

    question_mappings = {
        question_id: set(_split_ids(row["关联知识点ID"]))
        for question_id, row in questions.items()
    }
    assert all(
        not (question_mappings[question_id] & set(LESSON_IDS))
        for question_id in OUT_OF_SCOPE_SCHOOL_FINAL_IDS
    )
    eligible_pilot_ids = {
        question_id
        for question_id, mappings in question_mappings.items()
        if mappings & set(LESSON_IDS)
        and governance[question_id]["默认组卷资格"] == "是"
    }
    assert eligible_pilot_ids == SCHOOL_FINAL_IDS | original_ids

    formal_question_ids = set(questions)
    assert not {
        value
        for checkpoint in checkpoints
        for value in checkpoint.values()
        if isinstance(value, str) and value in formal_question_ids
    }

    assets = _rows_by_header(CANDIDATE_WORKBOOK, "知识点图表资产")
    pilot_assets = [row for row in assets if row["知识点ID"] in LESSON_IDS]
    assert len(pilot_assets) >= 6
    for row in pilot_assets:
        relative_path = Path(str(row["主资产相对路径"]))
        asset_path = CANDIDATE_ASSETS / relative_path
        assert asset_path.is_file()
        assert _sha256(asset_path) == row["文件SHA256"]

    process_control = (
        CANDIDATE_ASSETS
        / "knowledge/BEGIN-PT-L04/process-control.png"
    )
    width, height = _png_dimensions(process_control)
    assert height > width, "the four process-control flows must stay readable on phones"


def test_beginner_process_thread_pilot_stages_in_an_isolated_database(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    report = validate_content_package(CANDIDATE_WORKBOOK, CANDIDATE_ASSETS)
    assert report.status == "ready"
    assert report.gates == {
        "source_integrity": "passed",
        "teacher_parameters": "passed",
        "runtime_grading": "passed",
        "retest_pool": "passed",
    }
    assert report.findings == []

    with database.session_factory.begin() as session:
        imported = stage_content_package(
            session,
            CANDIDATE_WORKBOOK,
            CANDIDATE_ASSETS,
            "beginner-process-thread-pilot-local-review",
        )

    with database.session_factory() as session:
        version = session.get(ContentVersion, imported.content_version_id)
        assert version is not None
        assert version.status == "staging"
        assert version.validation_status == "ready"
        assert version.teacher_approved is False

        ordered_rows = session.execute(
            select(
                LearningStage.source_id,
                KnowledgePoint.source_id,
            )
            .join(
                LearningStageKnowledgePoint,
                LearningStageKnowledgePoint.stage_id == LearningStage.id,
            )
            .join(
                KnowledgePoint,
                KnowledgePoint.id
                == LearningStageKnowledgePoint.knowledge_point_id,
            )
            .where(
                LearningStage.content_version_id == imported.content_version_id,
                LearningStage.source_id.in_(STAGE_LESSON_IDS),
            )
            .order_by(
                LearningStage.stage_order,
                LearningStageKnowledgePoint.position,
            )
        ).all()
        assert ordered_rows == [
            (stage_id, lesson_id)
            for stage_id, lesson_ids in STAGE_LESSON_IDS.items()
            for lesson_id in lesson_ids
        ]

        eligible_pilot_question_ids = set(
            session.scalars(
                select(Question.source_id)
                .join(
                    QuestionKnowledgePoint,
                    QuestionKnowledgePoint.question_id == Question.id,
                )
                .join(
                    KnowledgePoint,
                    KnowledgePoint.id
                    == QuestionKnowledgePoint.knowledge_point_id,
                )
                .join(
                    QuestionGovernance,
                    QuestionGovernance.question_id == Question.id,
                )
                .where(
                    Question.content_version_id == imported.content_version_id,
                    KnowledgePoint.source_id.in_(LESSON_IDS),
                    QuestionGovernance.default_pool_eligible.is_(True),
                )
                .distinct()
            )
        )
        assert eligible_pilot_question_ids == SCHOOL_FINAL_IDS | {
            f"Q-BEGIN-PT-{index:03d}" for index in range(1, 19)
        }

        user_id = session.scalar(
            select(Enrollment.user_id).where(
                Enrollment.course_id == seeded_ids["course_id"]
            )
        )
        assert user_id is not None
        session.add(CoursePathContentBinding(
            course_id=seeded_ids["course_id"], content_version_id=imported.content_version_id,
            path_type="course_current", status="draft",
        ))
        session.flush()
        for stage_id, lesson_ids in STAGE_LESSON_IDS.items():
            for lesson_id in lesson_ids:
                navigation = load_knowledge_point_navigation(
                    session,
                    user_id=user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=imported.content_version_id,
                    stage_source_id=stage_id,
                    point_source_id=lesson_id,
                    stage_source_ids=tuple(STAGE_LESSON_IDS),
                    include_exam_extension=False,
                    path_type="beginner",
                )
                assert len(navigation.teaching_blocks) == 10
                assert sum(
                    block.block_type == "example"
                    and isinstance(block.payload, dict)
                    and block.payload.get("kind") == "checkpoint"
                    for block in navigation.teaching_blocks
                ) == 2
                image_blocks = [
                    block
                    for block in navigation.teaching_blocks
                    if block.block_type == "image"
                ]
                assert len(image_blocks) == 1
                assert image_blocks[0].asset_url is not None
                assert "path_type=beginner" in image_blocks[0].asset_url
                assert navigation.past_exam_questions == []
                assert navigation.review_practice_questions == []

        assets = list(
            session.scalars(
                select(ContentAsset).where(
                    ContentAsset.content_version_id == imported.content_version_id,
                    ContentAsset.source_id.like("BEGIN-PT-ASSET-L%"),
                )
            )
        )
        assert len(assets) == 6
        assert session.scalar(
            select(TeachingContentBlock).where(
                TeachingContentBlock.content_version_id
                == imported.content_version_id,
                TeachingContentBlock.source_id == "BEGIN-PT-BLK-L01-001",
            )
        ) is not None
        for asset in assets:
            assert asset.review_status == "approved"
            assert asset.primary_relative_path is not None
            asset_path = CANDIDATE_ASSETS / asset.primary_relative_path
            assert asset_path.is_file()
            assert _sha256(asset_path) == asset.hash_manifest
