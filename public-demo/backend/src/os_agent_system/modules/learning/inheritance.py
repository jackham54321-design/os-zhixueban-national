from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from os_agent_system.modules.content.models import (
    ContentVersion,
    Course,
    KnowledgePoint,
    KnowledgePointVersionMapping,
    User,
)
from os_agent_system.modules.learning.models import (
    MasteryInheritanceRecord,
    MasteryState,
)

_MAPPING_DECISIONS = frozenset(
    {"unchanged", "substantive_change", "split", "merged"}
)
_INHERITANCE_RULE_VERSION = "mastery-inheritance-v1"


class VersionInheritanceError(ValueError):
    pass


@dataclass(frozen=True)
class MasteryInheritanceResult:
    inherited_target_source_ids: tuple[str, ...]
    review_required_target_source_ids: tuple[str, ...]
    preserved_target_source_ids: tuple[str, ...]
    unmapped_source_mastery_source_ids: tuple[str, ...]


def register_knowledge_point_version_mapping(
    db: Session,
    *,
    source_content_version_id: str,
    target_content_version_id: str,
    source_knowledge_point_source_id: str,
    target_knowledge_point_source_id: str,
    decision: str,
    rule_version: str,
) -> KnowledgePointVersionMapping:
    if source_content_version_id == target_content_version_id:
        raise VersionInheritanceError("source and target content versions must differ")
    if decision not in _MAPPING_DECISIONS:
        raise VersionInheritanceError("mapping decision is not supported")
    if not rule_version:
        raise VersionInheritanceError("mapping rule version is required")
    _require_mapping_source_knowledge_point(
        db,
        content_version_id=source_content_version_id,
        source_id=source_knowledge_point_source_id,
        decision=decision,
    )
    _require_approved_knowledge_point(
        db,
        content_version_id=target_content_version_id,
        source_id=target_knowledge_point_source_id,
        role="target",
    )
    existing = db.scalar(
        select(KnowledgePointVersionMapping).where(
            KnowledgePointVersionMapping.source_content_version_id
            == source_content_version_id,
            KnowledgePointVersionMapping.target_content_version_id
            == target_content_version_id,
            KnowledgePointVersionMapping.source_knowledge_point_source_id
            == source_knowledge_point_source_id,
            KnowledgePointVersionMapping.target_knowledge_point_source_id
            == target_knowledge_point_source_id,
        )
    )
    if existing is not None:
        if existing.decision == decision and existing.rule_version == rule_version:
            return existing
        raise VersionInheritanceError("knowledge-point mapping already exists")
    mapping = KnowledgePointVersionMapping(
        source_content_version_id=source_content_version_id,
        target_content_version_id=target_content_version_id,
        source_knowledge_point_source_id=source_knowledge_point_source_id,
        target_knowledge_point_source_id=target_knowledge_point_source_id,
        decision=decision,
        rule_version=rule_version,
    )
    db.add(mapping)
    db.flush()
    return mapping


def derive_mastery_for_target_version(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    source_content_version_id: str,
    target_content_version_id: str,
    rule_version: str = _INHERITANCE_RULE_VERSION,
) -> MasteryInheritanceResult:
    if source_content_version_id == target_content_version_id:
        raise VersionInheritanceError("source and target content versions must differ")
    if not rule_version:
        raise VersionInheritanceError("inheritance rule version is required")
    if db.get(User, user_id) is None:
        raise VersionInheritanceError("user does not exist")
    if db.get(Course, course_id) is None:
        raise VersionInheritanceError("course does not exist")
    if db.get(ContentVersion, source_content_version_id) is None:
        raise VersionInheritanceError("source content version does not exist")
    if db.get(ContentVersion, target_content_version_id) is None:
        raise VersionInheritanceError("target content version does not exist")

    target_points = list(
        db.scalars(
            select(KnowledgePoint)
            .where(
                KnowledgePoint.content_version_id == target_content_version_id,
                KnowledgePoint.review_status == "approved",
            )
            .order_by(KnowledgePoint.source_id)
        )
    )
    mappings = list(
        db.scalars(
            select(KnowledgePointVersionMapping)
            .where(
                KnowledgePointVersionMapping.source_content_version_id
                == source_content_version_id,
                KnowledgePointVersionMapping.target_content_version_id
                == target_content_version_id,
            )
            .order_by(
                KnowledgePointVersionMapping.target_knowledge_point_source_id,
                KnowledgePointVersionMapping.source_knowledge_point_source_id,
            )
        )
    )
    mappings_by_target: dict[str, list[KnowledgePointVersionMapping]] = defaultdict(list)
    mappings_by_source: dict[str, list[KnowledgePointVersionMapping]] = defaultdict(list)
    for mapping in mappings:
        mappings_by_target[mapping.target_knowledge_point_source_id].append(mapping)
        mappings_by_source[mapping.source_knowledge_point_source_id].append(mapping)
    source_mastery_by_point = {
        state.knowledge_point_source_id: state
        for state in db.scalars(
            select(MasteryState).where(
                MasteryState.user_id == user_id,
                MasteryState.course_id == course_id,
                MasteryState.content_version_id == source_content_version_id,
                MasteryState.course_path_binding_id.is_(None),
            )
        )
    }
    mapped_source_ids = {
        mapping.source_knowledge_point_source_id for mapping in mappings
    }

    inherited: list[str] = []
    review_required: list[str] = []
    preserved: list[str] = []
    for target_point in target_points:
        existing_record = db.scalar(
            select(MasteryInheritanceRecord).where(
                MasteryInheritanceRecord.user_id == user_id,
                MasteryInheritanceRecord.course_id == course_id,
                MasteryInheritanceRecord.target_content_version_id
                == target_content_version_id,
                MasteryInheritanceRecord.target_knowledge_point_source_id
                == target_point.source_id,
                MasteryInheritanceRecord.rule_version == rule_version,
            )
        )
        if existing_record is not None:
            _append_existing_result(
                existing_record,
                inherited=inherited,
                review_required=review_required,
                preserved=preserved,
            )
            continue

        target_mastery = db.scalar(
            select(MasteryState)
            .where(
                MasteryState.user_id == user_id,
                MasteryState.course_id == course_id,
                MasteryState.content_version_id == target_content_version_id,
                MasteryState.course_path_binding_id.is_(None),
                MasteryState.knowledge_point_source_id == target_point.source_id,
            )
            .with_for_update()
        )
        target_mappings = mappings_by_target.get(target_point.source_id, [])
        if target_mastery is not None:
            _add_record(
                db,
                user_id=user_id,
                course_id=course_id,
                source_content_version_id=source_content_version_id,
                target_content_version_id=target_content_version_id,
                source_knowledge_point_source_id=(
                    target_mappings[0].source_knowledge_point_source_id
                    if len(target_mappings) == 1
                    else None
                ),
                source_mastery_state_id=None,
                target_knowledge_point_source_id=target_point.source_id,
                target_mastery_state_id=target_mastery.id,
                status="preserved",
                reason_code="target_mastery_exists",
                rule_version=rule_version,
            )
            preserved.append(target_point.source_id)
            continue
        if len(target_mappings) != 1:
            _add_record(
                db,
                user_id=user_id,
                course_id=course_id,
                source_content_version_id=source_content_version_id,
                target_content_version_id=target_content_version_id,
                source_knowledge_point_source_id=None,
                source_mastery_state_id=None,
                target_knowledge_point_source_id=target_point.source_id,
                target_mastery_state_id=None,
                status="review_required",
                reason_code=(
                    "target_unmapped" if not target_mappings else "mapping_ambiguous"
                ),
                rule_version=rule_version,
            )
            review_required.append(target_point.source_id)
            continue

        mapping = target_mappings[0]
        source_mastery = source_mastery_by_point.get(
            mapping.source_knowledge_point_source_id
        )
        if (
            mapping.decision != "unchanged"
            or len(mappings_by_source[mapping.source_knowledge_point_source_id]) != 1
        ):
            _add_record(
                db,
                user_id=user_id,
                course_id=course_id,
                source_content_version_id=source_content_version_id,
                target_content_version_id=target_content_version_id,
                source_knowledge_point_source_id=mapping.source_knowledge_point_source_id,
                source_mastery_state_id=(
                    source_mastery.id if source_mastery is not None else None
                ),
                target_knowledge_point_source_id=target_point.source_id,
                target_mastery_state_id=None,
                status="review_required",
                reason_code="mapping_requires_review",
                rule_version=rule_version,
            )
            review_required.append(target_point.source_id)
            continue
        if source_mastery is None:
            continue

        target_mastery = MasteryState(
            user_id=user_id,
            course_id=course_id,
            content_version_id=target_content_version_id,
            knowledge_point_source_id=target_point.source_id,
            mastery=source_mastery.mastery,
            evidence_count=source_mastery.evidence_count,
            algorithm_version=rule_version,
            last_attempt_id=None,
        )
        db.add(target_mastery)
        db.flush()
        _add_record(
            db,
            user_id=user_id,
            course_id=course_id,
            source_content_version_id=source_content_version_id,
            target_content_version_id=target_content_version_id,
            source_knowledge_point_source_id=mapping.source_knowledge_point_source_id,
            source_mastery_state_id=source_mastery.id,
            target_knowledge_point_source_id=target_point.source_id,
            target_mastery_state_id=target_mastery.id,
            status="inherited",
            reason_code="stable_mapping",
            rule_version=rule_version,
        )
        inherited.append(target_point.source_id)

    db.flush()
    return MasteryInheritanceResult(
        inherited_target_source_ids=tuple(sorted(inherited)),
        review_required_target_source_ids=tuple(sorted(review_required)),
        preserved_target_source_ids=tuple(sorted(preserved)),
        unmapped_source_mastery_source_ids=tuple(
            sorted(set(source_mastery_by_point) - mapped_source_ids)
        ),
    )


def _require_approved_knowledge_point(
    db: Session,
    *,
    content_version_id: str,
    source_id: str,
    role: str,
) -> KnowledgePoint:
    point = db.scalar(
        select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == content_version_id,
            KnowledgePoint.source_id == source_id,
            KnowledgePoint.review_status == "approved",
        )
    )
    if point is None:
        raise VersionInheritanceError(f"{role} knowledge point is not approved")
    return point


def _require_mapping_source_knowledge_point(
    db: Session,
    *,
    content_version_id: str,
    source_id: str,
    decision: str,
) -> KnowledgePoint:
    point = db.scalar(
        select(KnowledgePoint).where(
            KnowledgePoint.content_version_id == content_version_id,
            KnowledgePoint.source_id == source_id,
        )
    )
    if point is None:
        raise VersionInheritanceError("source knowledge point does not exist")
    if point.review_status == "approved":
        return point
    if point.review_status == "excluded" and decision != "unchanged":
        return point
    raise VersionInheritanceError("source knowledge point is not approved")


def _add_record(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    source_content_version_id: str,
    target_content_version_id: str,
    source_knowledge_point_source_id: str | None,
    source_mastery_state_id: str | None,
    target_knowledge_point_source_id: str,
    target_mastery_state_id: str | None,
    status: str,
    reason_code: str,
    rule_version: str,
) -> None:
    db.add(
        MasteryInheritanceRecord(
            user_id=user_id,
            course_id=course_id,
            source_content_version_id=source_content_version_id,
            target_content_version_id=target_content_version_id,
            source_knowledge_point_source_id=source_knowledge_point_source_id,
            source_mastery_state_id=source_mastery_state_id,
            target_knowledge_point_source_id=target_knowledge_point_source_id,
            target_mastery_state_id=target_mastery_state_id,
            status=status,
            reason_code=reason_code,
            rule_version=rule_version,
        )
    )
    db.flush()


def _append_existing_result(
    record: MasteryInheritanceRecord,
    *,
    inherited: list[str],
    review_required: list[str],
    preserved: list[str],
) -> None:
    if record.status == "inherited":
        inherited.append(record.target_knowledge_point_source_id)
    elif record.status == "review_required":
        review_required.append(record.target_knowledge_point_source_id)
    else:
        preserved.append(record.target_knowledge_point_source_id)
