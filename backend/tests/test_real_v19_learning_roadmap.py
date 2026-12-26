from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.approval import apply_teacher_approval
from os_agent_system.modules.content.importer import (
    _runtime_review_status,
    stage_content_package,
)
from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    KnowledgePoint,
    KnowledgeRelation,
    LayeredContent,
    LearningStage,
    LearningStageKnowledgePoint,
)
from os_agent_system.modules.learning.confusable_content import (
    find_confusable_comparison,
)
from os_agent_system.modules.learning.roadmap import (
    RoadmapPointInput,
    RoadmapRelationInput,
    build_stage_roadmap,
)

KG_ROOT = Path(__file__).resolve().parents[3]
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
V19_APPROVAL = (
    KG_ROOT
    / "outputs"
    / "20260730-os-agent-retest-policy"
    / "teacher-approval-v1.9.json"
)

EXPECTED_STAGE_POINT_COUNTS = {
    "STG-02-1": 11,
    "STG-02-2": 45,
    "STG-04-1": 2,
    "STG-04-2": 36,
    "STG-04-3": 4,
}


@pytest.mark.parametrize(
    "source_status",
    ["未通过", "审核未通过", "不通过", "尚未核验"],
)
def test_runtime_review_status_never_approves_negated_source_status(
    source_status: str,
) -> None:
    assert _runtime_review_status(source_status) == "pending"


@pytest.mark.skipif(
    not V19_ADAPTIVE_WORKBOOK.is_file()
    or not ASSETS.is_dir()
    or not V19_APPROVAL.is_file(),
    reason="v1.9 adaptive package absent",
)
def test_real_v19_restaging_repairs_legacy_runtime_review_statuses(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        imported = stage_content_package(
            session,
            V19_ADAPTIVE_WORKBOOK,
            ASSETS,
            "v1.9",
        )
    with database.session_factory.begin() as session:
        apply_teacher_approval(session, V19_APPROVAL)

    with database.session_factory.begin() as session:
        points = list(
            session.scalars(
                select(KnowledgePoint)
                .where(
                    KnowledgePoint.content_version_id
                    == imported.content_version_id,
                    KnowledgePoint.review_status == "approved",
                )
                .limit(2)
            )
        )
        point = points[0] if points else None
        rejected_point = points[1] if len(points) > 1 else None
        excluded_point = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == imported.content_version_id,
                KnowledgePoint.review_status == "excluded",
            )
        )
        relation = session.scalar(
            select(KnowledgeRelation).where(
                KnowledgeRelation.content_version_id == imported.content_version_id,
                KnowledgeRelation.review_status == "approved",
            )
        )
        layered = session.scalar(
            select(LayeredContent).where(
                LayeredContent.content_version_id == imported.content_version_id,
                LayeredContent.review_status == "approved",
            )
        )
        version = session.get(ContentVersion, imported.content_version_id)
        assert point is not None
        assert rejected_point is not None
        assert excluded_point is not None
        assert relation is not None
        assert layered is not None
        assert version is not None
        point.review_status = "资料核验通过"
        rejected_point.review_status = "审核未通过"
        relation.review_status = "教材顺序核验通过"
        layered.review_status = "结构与来源已核验"
        session.flush()
        version.materialization_sha256 = content_materialization_sha256(
            session,
            version.id,
        )

    with database.session_factory.begin() as session:
        restaged = stage_content_package(
            session,
            V19_ADAPTIVE_WORKBOOK,
            ASSETS,
            "v1.9",
        )

    with database.session_factory() as session:
        statuses = {
            "point": session.get(KnowledgePoint, point.id).review_status,
            "rejected_point": session.get(
                KnowledgePoint,
                rejected_point.id,
            ).review_status,
            "excluded_point": session.get(
                KnowledgePoint,
                excluded_point.id,
            ).review_status,
            "relation": session.get(KnowledgeRelation, relation.id).review_status,
            "layered": session.get(LayeredContent, layered.id).review_status,
        }
        version = session.get(ContentVersion, imported.content_version_id)
        assert version is not None
        assert statuses == {
            "point": "approved",
            "rejected_point": "pending",
            "excluded_point": "excluded",
            "relation": "approved",
            "layered": "approved",
        }
        assert restaged.status == "approved"
        assert version.materialization_sha256 == content_materialization_sha256(
            session,
            version.id,
        )


@pytest.mark.skipif(
    not V19_ADAPTIVE_WORKBOOK.is_file()
    or not ASSETS.is_dir()
    or not V19_APPROVAL.is_file(),
    reason="v1.9 adaptive package absent",
)
def test_real_v19_two_chapter_roadmaps_are_complete_stable_and_unique(
    database: Database,
) -> None:
    with database.session_factory.begin() as session:
        import_result = stage_content_package(
            session,
            V19_ADAPTIVE_WORKBOOK,
            ASSETS,
            "v1.9",
        )
    with database.session_factory.begin() as session:
        apply_teacher_approval(session, V19_APPROVAL)

    all_main_source_ids: list[str] = []
    actual_stage_point_counts: dict[str, int] = {}

    with database.session_factory() as session:
        stages = list(
            session.scalars(
                select(LearningStage)
                .where(
                    LearningStage.content_version_id
                    == import_result.content_version_id,
                    LearningStage.source_id.in_(EXPECTED_STAGE_POINT_COUNTS),
                    LearningStage.parameter_status == "approved",
                )
                .order_by(LearningStage.stage_order, LearningStage.source_id)
            )
        )
        approved_relations = list(
            session.scalars(
                select(KnowledgeRelation)
                .where(
                    KnowledgeRelation.content_version_id
                    == import_result.content_version_id,
                    KnowledgeRelation.review_status == "approved",
                )
                .order_by(KnowledgeRelation.source_id)
            )
        )

        point_status_counts = dict(
            session.execute(
                select(KnowledgePoint.review_status, func.count())
                .where(
                    KnowledgePoint.content_version_id
                    == import_result.content_version_id
                )
                .group_by(KnowledgePoint.review_status)
            ).tuples().all()
        )
        relation_status_counts = dict(
            session.execute(
                select(KnowledgeRelation.review_status, func.count())
                .where(
                    KnowledgeRelation.content_version_id
                    == import_result.content_version_id
                )
                .group_by(KnowledgeRelation.review_status)
            ).tuples().all()
        )
        assert point_status_counts == {"approved": 327, "excluded": 4}
        assert relation_status_counts == {"approved": 326, "excluded": 5}
        assert {stage.source_id for stage in stages} == set(
            EXPECTED_STAGE_POINT_COUNTS
        )
        workbook_sha256 = session.scalar(
            select(ContentVersion.workbook_sha256).where(
                ContentVersion.id == import_result.content_version_id
            )
        )
        assert workbook_sha256 is not None
        all_point_source_by_database_id = dict(
            session.execute(
                select(KnowledgePoint.id, KnowledgePoint.source_id).where(
                    KnowledgePoint.content_version_id
                    == import_result.content_version_id
                )
            ).tuples().all()
        )
        all_confusable_relations = [
            relation
            for relation in approved_relations
            if relation.relation_type == "易混淆"
        ]
        assert len(all_confusable_relations) == 11
        for relation in all_confusable_relations:
            matched = find_confusable_comparison(
                workbook_sha256=workbook_sha256,
                relation_source_id=relation.source_id,
                from_source_id=all_point_source_by_database_id[
                    relation.from_knowledge_point_id
                ],
                to_source_id=all_point_source_by_database_id[
                    relation.to_knowledge_point_id
                ],
            )
            assert matched is not None
            _, comparison = matched
            assert comparison.core_difference
            assert comparison.from_explanation
            assert comparison.to_explanation
            assert comparison.judgment_tip

        for stage in stages:
            point_rows = list(
                session.execute(
                    select(KnowledgePoint, LearningStageKnowledgePoint.position)
                    .join(
                        LearningStageKnowledgePoint,
                        LearningStageKnowledgePoint.knowledge_point_id
                        == KnowledgePoint.id,
                    )
                    .where(
                        LearningStageKnowledgePoint.content_version_id
                        == import_result.content_version_id,
                        LearningStageKnowledgePoint.stage_id == stage.id,
                        KnowledgePoint.content_version_id
                        == import_result.content_version_id,
                        KnowledgePoint.review_status == "approved",
                    )
                    .order_by(
                        LearningStageKnowledgePoint.position,
                        KnowledgePoint.source_id,
                    )
                ).tuples()
            )
            point_source_by_database_id = {
                point.id: point.source_id for point, _ in point_rows
            }
            point_inputs = [
                RoadmapPointInput(
                    source_id=point.source_id,
                    name=point.name,
                    chapter=point.chapter,
                    learning_unit=point.learning_unit,
                    node_type=point.node_type,
                    position=position,
                )
                for point, position in point_rows
            ]
            relation_inputs = [
                RoadmapRelationInput(
                    source_id=relation.source_id,
                    from_source_id=point_source_by_database_id[
                        relation.from_knowledge_point_id
                    ],
                    to_source_id=point_source_by_database_id[
                        relation.to_knowledge_point_id
                    ],
                    relation_type=relation.relation_type,
                )
                for relation in approved_relations
                if relation.from_knowledge_point_id
                in point_source_by_database_id
                and relation.to_knowledge_point_id
                in point_source_by_database_id
            ]

            first = build_stage_roadmap(point_inputs, relation_inputs)
            repeated = build_stage_roadmap(
                list(reversed(point_inputs)),
                list(reversed(relation_inputs)),
            )
            without_confusable = build_stage_roadmap(
                point_inputs,
                [
                    relation
                    for relation in relation_inputs
                    if relation.relation_type != "易混淆"
                ],
            )

            actual_stage_point_counts[stage.source_id] = len(
                first.ordered_source_ids
            )
            assert first == repeated
            assert first.ordered_source_ids == without_confusable.ordered_source_ids
            assert len(first.ordered_source_ids) == len(
                set(first.ordered_source_ids)
            )
            all_main_source_ids.extend(first.ordered_source_ids)

        approved_beginner_content_count = session.scalar(
            select(func.count(func.distinct(LayeredContent.knowledge_point_id)))
            .join(
                KnowledgePoint,
                KnowledgePoint.id == LayeredContent.knowledge_point_id,
            )
            .where(
                LayeredContent.content_version_id
                == import_result.content_version_id,
                LayeredContent.review_status == "approved",
                LayeredContent.beginner_explanation.is_not(None),
                KnowledgePoint.source_id.in_(all_main_source_ids),
            )
        )
        assert approved_beginner_content_count == 98
        approved_reinforcement_content_count = session.scalar(
            select(func.count(func.distinct(LayeredContent.knowledge_point_id)))
            .join(
                KnowledgePoint,
                KnowledgePoint.id == LayeredContent.knowledge_point_id,
            )
            .where(
                LayeredContent.content_version_id
                == import_result.content_version_id,
                LayeredContent.review_status == "approved",
                LayeredContent.reinforcement_explanation.is_not(None),
                KnowledgePoint.source_id.in_(all_main_source_ids),
            )
        )
        assert approved_reinforcement_content_count == 98
        prototype_learning_targets = list(
            session.execute(
                select(
                    KnowledgePoint.source_id,
                    KnowledgePoint.learning_objective,
                    KnowledgePoint.mastery_requirement,
                    KnowledgePoint.teaching_scope,
                ).where(
                    KnowledgePoint.content_version_id
                    == import_result.content_version_id,
                    KnowledgePoint.source_id.in_(all_main_source_ids),
                    KnowledgePoint.review_status == "approved",
                )
            ).tuples()
        )
        assert len(prototype_learning_targets) == 98
        for (
            _source_id,
            learning_objective,
            mastery_requirement,
            teaching_scope,
        ) in prototype_learning_targets:
            assert learning_objective is not None and learning_objective.strip()
            assert mastery_requirement is not None and mastery_requirement.strip()
            assert teaching_scope is not None and teaching_scope.strip()
        prototype_aliases = {
            source_id: aliases
            for source_id, aliases in session.execute(
                select(KnowledgePoint.source_id, KnowledgePoint.aliases).where(
                    KnowledgePoint.content_version_id
                    == import_result.content_version_id,
                    KnowledgePoint.source_id.in_(all_main_source_ids),
                    KnowledgePoint.review_status == "approved",
                    KnowledgePoint.aliases != [],
                )
            ).tuples()
            if aliases
        }
        assert len(prototype_aliases) == 34
        assert prototype_aliases["KP-02-040"] == [
            "PCB",
            "Process Control Block",
        ]
        assert prototype_aliases["KP-04-038"] == [
            "TLB",
            "Translation Lookaside Buffer",
        ]
        prototype_database_ids = set(
            session.scalars(
                select(KnowledgePoint.id).where(
                    KnowledgePoint.content_version_id
                    == import_result.content_version_id,
                    KnowledgePoint.source_id.in_(all_main_source_ids),
                )
            )
        )
        prototype_confusable_relations = [
            relation
            for relation in approved_relations
            if relation.relation_type == "易混淆"
            and relation.from_knowledge_point_id in prototype_database_ids
            and relation.to_knowledge_point_id in prototype_database_ids
        ]
        assert len(prototype_confusable_relations) == 6

    assert actual_stage_point_counts == EXPECTED_STAGE_POINT_COUNTS
    assert len(all_main_source_ids) == 98
    assert len(set(all_main_source_ids)) == 98
