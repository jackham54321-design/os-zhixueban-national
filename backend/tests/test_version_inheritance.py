from __future__ import annotations

import pytest
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    CoursePathContentBinding,
    KnowledgePoint,
)
from os_agent_system.modules.learning.inheritance import (
    VersionInheritanceError,
    derive_mastery_for_target_version,
    register_knowledge_point_version_mapping,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceRecord,
    MasteryState,
)


def _create_target_version(
    database: Database,
    *,
    source_ids: tuple[str, ...],
    label: str = "test-v2",
) -> str:
    with database.session_factory.begin() as session:
        version = ContentVersion(
            label=label,
            workbook_sha256=(label[0] * 64),
            assets_sha256=(label[-1] * 64),
            source_workbook=f"/fixture/{label}.xlsx",
            source_assets=f"/fixture/{label}-assets",
            status="published",
            validation_status="ready",
            validation_report={},
            teacher_approved=True,
        )
        session.add(version)
        session.flush()
        session.add_all(
            [
                KnowledgePoint(
                    content_version_id=version.id,
                    source_id=source_id,
                    chapter_order=1,
                    chapter="进程管理",
                    learning_unit="版本迁移",
                    node_type="knowledge_point",
                    name=source_id,
                    review_status="approved",
                )
                for source_id in source_ids
            ]
        )
        return version.id


def _add_source_mastery(
    database: Database,
    *,
    user_id: str,
    course_id: str,
    content_version_id: str,
    knowledge_point_source_id: str,
    mastery: float = 0.75,
    evidence_count: int = 4,
) -> None:
    with database.session_factory.begin() as session:
        session.add(
            MasteryState(
                user_id=user_id,
                course_id=course_id,
                content_version_id=content_version_id,
                knowledge_point_source_id=knowledge_point_source_id,
                mastery=mastery,
                evidence_count=evidence_count,
                algorithm_version="mastery-ewma-v1",
            )
        )


def _source_user_id(database: Database) -> str:
    from os_agent_system.modules.content.models import Course, User

    with database.session_factory() as session:
        user_id = session.scalar(select(User.id).limit(1))
        course_id = session.scalar(select(Course.id).limit(1))
    assert user_id is not None
    assert course_id is not None
    return user_id


def test_stable_mapping_derives_once_without_rewriting_source_evidence(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _source_user_id(database)
    target_version_id = _create_target_version(
        database,
        source_ids=("KP-02-001",),
    )
    _add_source_mastery(
        database,
        user_id=user_id,
        course_id=seeded_ids["course_id"],
        content_version_id=seeded_ids["content_version_id"],
        knowledge_point_source_id="KP-01-001",
    )

    with database.session_factory.begin() as session:
        register_knowledge_point_version_mapping(
            session,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-02-001",
            decision="unchanged",
            rule_version="mapping-v1",
        )
        first = derive_mastery_for_target_version(
            session,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            rule_version="mastery-inheritance-v1",
        )

    assert first.inherited_target_source_ids == ("KP-02-001",)
    assert first.review_required_target_source_ids == ()

    with database.session_factory.begin() as session:
        source = session.scalar(
            select(MasteryState).where(
                MasteryState.user_id == user_id,
                MasteryState.content_version_id == seeded_ids["content_version_id"],
                MasteryState.knowledge_point_source_id == "KP-01-001",
            )
        )
        target = session.scalar(
            select(MasteryState).where(
                MasteryState.user_id == user_id,
                MasteryState.content_version_id == target_version_id,
                MasteryState.knowledge_point_source_id == "KP-02-001",
            )
        )
        assert source is not None
        assert target is not None
        assert (source.mastery, source.evidence_count, source.last_attempt_id) == (
            0.75,
            4,
            None,
        )
        assert (target.mastery, target.evidence_count, target.last_attempt_id) == (
            0.75,
            4,
            None,
        )
        assert target.algorithm_version == "mastery-inheritance-v1"

        second = derive_mastery_for_target_version(
            session,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            rule_version="mastery-inheritance-v1",
        )
        record_count = session.scalar(
            select(func.count()).select_from(MasteryInheritanceRecord)
        )

    assert second == first
    assert record_count == 1


def test_legacy_inheritance_never_selects_an_arbitrary_bound_generation(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _source_user_id(database)
    target_version_id = _create_target_version(
        database,
        source_ids=("KP-02-001",),
        label="bound-generations-v2",
    )
    with database.session_factory.begin() as session:
        session.add_all(
            [
                CoursePathContentBinding(
                    course_id=seeded_ids["course_id"],
                    path_type="exam_408",
                    content_version_id=seeded_ids["content_version_id"],
                    status="retired",
                ),
                CoursePathContentBinding(
                    course_id=seeded_ids["course_id"],
                    path_type="exam_408",
                    content_version_id=seeded_ids["content_version_id"],
                    status="draft",
                ),
            ]
        )
        session.flush()
        bindings = list(
            session.scalars(
                select(CoursePathContentBinding).where(
                    CoursePathContentBinding.course_id == seeded_ids["course_id"],
                    CoursePathContentBinding.path_type == "exam_408",
                )
            )
        )
        assert len(bindings) == 2
        session.add_all(
            [
                MasteryState(
                    user_id=user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    course_path_binding_id=bindings[0].id,
                    knowledge_point_source_id="KP-01-001",
                    mastery=0.1,
                    evidence_count=1,
                ),
                MasteryState(
                    user_id=user_id,
                    course_id=seeded_ids["course_id"],
                    content_version_id=seeded_ids["content_version_id"],
                    course_path_binding_id=bindings[1].id,
                    knowledge_point_source_id="KP-01-001",
                    mastery=0.9,
                    evidence_count=9,
                ),
            ]
        )
        register_knowledge_point_version_mapping(
            session,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-02-001",
            decision="unchanged",
            rule_version="mapping-v1",
        )
        result = derive_mastery_for_target_version(
            session,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
        )

    assert result.inherited_target_source_ids == ()
    with database.session_factory() as session:
        assert (
            session.scalar(
                select(MasteryState).where(
                    MasteryState.user_id == user_id,
                    MasteryState.content_version_id == target_version_id,
                    MasteryState.course_path_binding_id.is_(None),
                )
            )
            is None
        )


def test_mapping_registration_is_idempotent_and_rejects_reclassification(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    target_version_id = _create_target_version(
        database,
        source_ids=("KP-02-001",),
        label="mapping-v2",
    )

    with database.session_factory.begin() as session:
        mapping = register_knowledge_point_version_mapping(
            session,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-02-001",
            decision="unchanged",
            rule_version="mapping-v1",
        )
        assert (
            register_knowledge_point_version_mapping(
                session,
                source_content_version_id=seeded_ids["content_version_id"],
                target_content_version_id=target_version_id,
                source_knowledge_point_source_id="KP-01-001",
                target_knowledge_point_source_id="KP-02-001",
                decision="unchanged",
                rule_version="mapping-v1",
            ).id
            == mapping.id
        )
        with pytest.raises(VersionInheritanceError, match="already exists"):
            register_knowledge_point_version_mapping(
                session,
                source_content_version_id=seeded_ids["content_version_id"],
                target_content_version_id=target_version_id,
                source_knowledge_point_source_id="KP-01-001",
                target_knowledge_point_source_id="KP-02-001",
                decision="substantive_change",
                rule_version="mapping-v1",
            )
        with pytest.raises(VersionInheritanceError, match="must differ"):
            register_knowledge_point_version_mapping(
                session,
                source_content_version_id=seeded_ids["content_version_id"],
                target_content_version_id=seeded_ids["content_version_id"],
                source_knowledge_point_source_id="KP-01-001",
                target_knowledge_point_source_id="KP-01-002",
                decision="unchanged",
                rule_version="mapping-v1",
            )


def test_excluded_source_can_only_register_a_review_required_mapping(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    target_version_id = _create_target_version(
        database,
        source_ids=("KP-02-001",),
        label="excluded-source-v2",
    )
    with database.session_factory.begin() as session:
        source = session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.content_version_id == seeded_ids["content_version_id"],
                KnowledgePoint.source_id == "KP-01-001",
            )
        )
        assert source is not None
        source.review_status = "excluded"
        with pytest.raises(VersionInheritanceError, match="not approved"):
            register_knowledge_point_version_mapping(
                session,
                source_content_version_id=seeded_ids["content_version_id"],
                target_content_version_id=target_version_id,
                source_knowledge_point_source_id="KP-01-001",
                target_knowledge_point_source_id="KP-02-001",
                decision="unchanged",
                rule_version="mapping-v1",
            )
        mapping = register_knowledge_point_version_mapping(
            session,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-02-001",
            decision="merged",
            rule_version="mapping-v1",
        )
        assert mapping.decision == "merged"


def test_one_source_cannot_be_auto_inherited_into_multiple_targets(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _source_user_id(database)
    target_version_id = _create_target_version(
        database,
        source_ids=("KP-02-001", "KP-02-002"),
        label="split-v2",
    )
    _add_source_mastery(
        database,
        user_id=user_id,
        course_id=seeded_ids["course_id"],
        content_version_id=seeded_ids["content_version_id"],
        knowledge_point_source_id="KP-01-001",
    )

    with database.session_factory.begin() as session:
        for target_source_id in ("KP-02-001", "KP-02-002"):
            register_knowledge_point_version_mapping(
                session,
                source_content_version_id=seeded_ids["content_version_id"],
                target_content_version_id=target_version_id,
                source_knowledge_point_source_id="KP-01-001",
                target_knowledge_point_source_id=target_source_id,
                decision="unchanged",
                rule_version="mapping-v1",
            )
        result = derive_mastery_for_target_version(
            session,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            rule_version="mastery-inheritance-v1",
        )

    assert result.inherited_target_source_ids == ()
    assert result.review_required_target_source_ids == ("KP-02-001", "KP-02-002")
    with database.session_factory() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(MasteryState)
                .where(MasteryState.content_version_id == target_version_id)
            )
            == 0
        )


def test_changed_and_unmapped_targets_require_review_without_copying_mastery(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _source_user_id(database)
    target_version_id = _create_target_version(
        database,
        source_ids=("KP-02-001", "KP-02-002"),
        label="review-v2",
    )
    _add_source_mastery(
        database,
        user_id=user_id,
        course_id=seeded_ids["course_id"],
        content_version_id=seeded_ids["content_version_id"],
        knowledge_point_source_id="KP-01-001",
    )

    with database.session_factory.begin() as session:
        register_knowledge_point_version_mapping(
            session,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-02-001",
            decision="substantive_change",
            rule_version="mapping-v1",
        )
        result = derive_mastery_for_target_version(
            session,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            rule_version="mastery-inheritance-v1",
        )

    assert result.inherited_target_source_ids == ()
    assert result.review_required_target_source_ids == ("KP-02-001", "KP-02-002")

    with database.session_factory() as session:
        target_mastery_count = session.scalar(
            select(func.count())
            .select_from(MasteryState)
            .where(MasteryState.content_version_id == target_version_id)
        )
        reviews = list(
            session.scalars(
                select(MasteryInheritanceRecord)
                .where(MasteryInheritanceRecord.target_content_version_id == target_version_id)
                .order_by(MasteryInheritanceRecord.target_knowledge_point_source_id)
            )
        )

    assert target_mastery_count == 0
    review_reasons = [
        (review.target_knowledge_point_source_id, review.reason_code)
        for review in reviews
    ]
    assert review_reasons == [
        ("KP-02-001", "mapping_requires_review"),
        ("KP-02-002", "target_unmapped"),
    ]
    assert {review.status for review in reviews} == {"review_required"}


def test_split_merge_removed_and_existing_target_state_never_auto_overwrite(
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    user_id = _source_user_id(database)
    target_version_id = _create_target_version(
        database,
        source_ids=("KP-02-001", "KP-02-002", "KP-02-003"),
        label="mixed-v2",
    )
    for source_id in ("KP-01-001", "KP-01-002", "KP-99-001"):
        _add_source_mastery(
            database,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            knowledge_point_source_id=source_id,
        )

    with database.session_factory.begin() as session:
        register_knowledge_point_version_mapping(
            session,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            source_knowledge_point_source_id="KP-01-001",
            target_knowledge_point_source_id="KP-02-001",
            decision="split",
            rule_version="mapping-v1",
        )
        register_knowledge_point_version_mapping(
            session,
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            source_knowledge_point_source_id="KP-01-002",
            target_knowledge_point_source_id="KP-02-002",
            decision="merged",
            rule_version="mapping-v1",
        )
        session.add(
            MasteryState(
                user_id=user_id,
                course_id=seeded_ids["course_id"],
                content_version_id=target_version_id,
                knowledge_point_source_id="KP-02-003",
                mastery=0.3,
                evidence_count=1,
                algorithm_version="mastery-ewma-v1",
            )
        )
        result = derive_mastery_for_target_version(
            session,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            source_content_version_id=seeded_ids["content_version_id"],
            target_content_version_id=target_version_id,
            rule_version="mastery-inheritance-v1",
        )

    assert result.inherited_target_source_ids == ()
    assert result.review_required_target_source_ids == (
        "KP-02-001",
        "KP-02-002",
    )
    assert result.preserved_target_source_ids == ("KP-02-003",)
    assert result.unmapped_source_mastery_source_ids == ("KP-99-001",)

    with database.session_factory() as session:
        existing_target = session.scalar(
            select(MasteryState).where(
                MasteryState.content_version_id == target_version_id,
                MasteryState.knowledge_point_source_id == "KP-02-003",
            )
        )
        reviews = {
            record.target_knowledge_point_source_id: record.reason_code
            for record in session.scalars(
                select(MasteryInheritanceRecord).where(
                    MasteryInheritanceRecord.target_content_version_id
                    == target_version_id
                )
            )
        }

    assert existing_target is not None
    assert (existing_target.mastery, existing_target.evidence_count) == (0.3, 1)
    assert reviews == {
        "KP-02-001": "mapping_requires_review",
        "KP-02-002": "mapping_requires_review",
        "KP-02-003": "target_mastery_exists",
    }
