from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from os_agent_system.modules.content.materialization import (
    content_materialization_sha256,
)
from os_agent_system.modules.content.models import (
    ContentVersion,
    LearningStage,
    RemediationRoute,
    StageBlueprint,
)

REQUIRED_MASTERY_RULES = tuple(f"MR-{index:02d}" for index in range(1, 11))
APPROVED_DECISIONS = {"approved", "modified", "approved_with_modification"}
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ApprovalBlocker:
    code: str
    message: str


class ContentApprovalBlocked(RuntimeError):
    def __init__(self, blockers: list[ApprovalBlocker]) -> None:
        super().__init__("content version cannot be teacher-approved")
        self.blockers = blockers


@dataclass(frozen=True)
class ApprovalResult:
    content_version_id: str
    status: str
    teacher_approved: bool
    approval_file_sha256: str


def _string(value: object) -> str:
    return str(value or "").strip()


def _decision(value: object) -> str:
    if not isinstance(value, dict):
        return ""
    return _string(value.get("decision"))


def _load_approval(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ContentApprovalBlocked(
            [ApprovalBlocker("approval_file_invalid", str(error))]
        ) from error
    if not isinstance(payload, dict):
        raise ContentApprovalBlocked(
            [
                ApprovalBlocker(
                    "approval_file_invalid",
                    "approval record must be a JSON object",
                )
            ]
        )
    return payload, raw


def _validate_payload(payload: dict[str, Any]) -> list[ApprovalBlocker]:
    blockers: list[ApprovalBlocker] = []
    if _string(payload.get("schema_version")) != "1.0":
        blockers.append(
            ApprovalBlocker(
                "approval_schema_unsupported",
                "approval schema_version must be 1.0",
            )
        )
    if _string(payload.get("approval_status")) != "approved":
        blockers.append(
            ApprovalBlocker(
                "approval_status_not_approved",
                "approval_status must be approved",
            )
        )

    workbook_sha256 = _string(payload.get("workbook_sha256"))
    if not SHA256_PATTERN.fullmatch(workbook_sha256):
        blockers.append(
            ApprovalBlocker(
                "workbook_sha256_invalid",
                "workbook_sha256 must be a lowercase SHA-256 digest",
            )
        )
    assets_sha256 = _string(payload.get("assets_sha256"))
    if not SHA256_PATTERN.fullmatch(assets_sha256):
        blockers.append(
            ApprovalBlocker(
                "assets_sha256_invalid",
                "assets_sha256 must be a lowercase SHA-256 digest",
            )
        )
    if not _string(payload.get("content_version")):
        blockers.append(
            ApprovalBlocker(
                "content_version_missing",
                "content_version is required",
            )
        )

    approved_by = payload.get("approved_by")
    required_identity = ("name", "role", "organization", "approved_at")
    if not isinstance(approved_by, dict) or any(
        not _string(approved_by.get(field)) for field in required_identity
    ):
        blockers.append(
            ApprovalBlocker(
                "approver_identity_incomplete",
                "approved_by requires name, role, organization and approved_at",
            )
        )
    elif isinstance(approved_by, dict):
        try:
            date.fromisoformat(_string(approved_by.get("approved_at"))[:10])
        except ValueError:
            blockers.append(
                ApprovalBlocker(
                    "approved_at_invalid",
                    "approved_at must begin with an ISO date",
                )
            )

    decisions = payload.get("decisions")
    if not isinstance(decisions, dict):
        blockers.append(
            ApprovalBlocker(
                "approval_decisions_missing",
                "decisions must be a JSON object",
            )
        )
        return blockers

    mastery_rules = decisions.get("mastery_rules")
    if not isinstance(mastery_rules, dict):
        blockers.append(
            ApprovalBlocker(
                "mastery_rule_decision_incomplete",
                "all MR-01 through MR-10 decisions are required",
            )
        )
    else:
        invalid_rules = [
            rule_id
            for rule_id in REQUIRED_MASTERY_RULES
            if _decision(mastery_rules.get(rule_id)) not in APPROVED_DECISIONS
        ]
        if invalid_rules:
            blockers.append(
                ApprovalBlocker(
                    "mastery_rule_decision_incomplete",
                    f"unapproved mastery rules: {', '.join(invalid_rules)}",
                )
            )

    if _decision(decisions.get("stage_blueprints")) not in APPROVED_DECISIONS:
        blockers.append(
            ApprovalBlocker(
                "stage_blueprint_decision_incomplete",
                "stage_blueprints decision must be approved or modified",
            )
        )
    if _decision(decisions.get("remediation_routes")) not in APPROVED_DECISIONS:
        blockers.append(
            ApprovalBlocker(
                "remediation_route_decision_incomplete",
                "remediation_routes decision must be approved or modified",
            )
        )
    return blockers


def _canonicalize_runtime_parameter_states(
    db: Session,
    content_version_id: str,
) -> None:
    for model, field in (
        (LearningStage, LearningStage.parameter_status),
        (StageBlueprint, StageBlueprint.parameter_status),
        (RemediationRoute, RemediationRoute.rule_status),
    ):
        db.execute(
            update(model)
            .where(model.content_version_id == content_version_id, field != "excluded")
            .values({field.key: "approved"})
        )
    db.flush()


def _runtime_parameter_states_are_canonical(
    db: Session,
    content_version_id: str,
) -> bool:
    for model, field in (
        (LearningStage, LearningStage.parameter_status),
        (StageBlueprint, StageBlueprint.parameter_status),
        (RemediationRoute, RemediationRoute.rule_status),
    ):
        noncanonical = db.scalar(
            select(func.count())
            .select_from(model)
            .where(
                model.content_version_id == content_version_id,
                field.not_in(("approved", "excluded")),
            )
        )
        if noncanonical:
            return False
    return True


def apply_teacher_approval(
    db: Session,
    approval_path: Path,
    *,
    teacher_user_id: str | None = None,
    request_id: str | None = None,
) -> ApprovalResult:
    resolved_path = approval_path.resolve()
    payload, raw = _load_approval(resolved_path)
    blockers = _validate_payload(payload)
    if blockers:
        raise ContentApprovalBlocked(blockers)

    workbook_sha256 = _string(payload["workbook_sha256"])
    assets_sha256 = _string(payload["assets_sha256"])
    version = db.scalar(
        select(ContentVersion).where(
            ContentVersion.workbook_sha256 == workbook_sha256,
            ContentVersion.assets_sha256 == assets_sha256,
        )
    )
    if version is None:
        raise ContentApprovalBlocked(
            [
                ApprovalBlocker(
                    "content_version_not_staged",
                    "no staged content version matches workbook_sha256",
                )
            ]
        )

    if db.get_bind().dialect.name == "postgresql":
        from os_agent_system.modules.content.database_api import (
            ContentDatabaseError,
            approve_content_version,
        )
        if not teacher_user_id or not request_id:
            raise ContentApprovalBlocked([ApprovalBlocker(
                "approval_actor_request_required", "teacher-user-id and request-id are required",
            )])
        digest = _string(payload.get("materialization_sha256"))
        if not SHA256_PATTERN.fullmatch(digest):
            raise ContentApprovalBlocked([ApprovalBlocker(
                "materialization_sha256_invalid", "the reviewed materialization digest is required",
            )])
        file_digest = hashlib.sha256(raw).hexdigest()
        try:
            with db.begin_nested():
                approve_content_version(
                    db, content_version_id=version.id, teacher_user_id=teacher_user_id,
                    workbook_sha256=workbook_sha256, assets_sha256=assets_sha256,
                    materialization_sha256=digest, approval_file_sha256=file_digest,
                    request_id=request_id, raw_approval=raw.decode("utf-8"),
                )
        except ContentDatabaseError as error:
            raise ContentApprovalBlocked([ApprovalBlocker(error.code, error.code)]) from error
        db.expire(version)
        return ApprovalResult(version.id, version.status, version.teacher_approved, file_digest)

    state_blockers: list[ApprovalBlocker] = []
    if version.label != _string(payload["content_version"]):
        state_blockers.append(
            ApprovalBlocker(
                "content_version_label_mismatch",
                (
                    f"approval names {_string(payload['content_version'])}, "
                    f"but staged version is {version.label}"
                ),
            )
        )
    validation_gates = version.validation_report.get("gates")
    if (
        not isinstance(validation_gates, dict)
        or validation_gates.get("source_integrity") != "passed"
        or validation_gates.get("teacher_parameters") != "passed"
    ):
        state_blockers.append(
            ApprovalBlocker(
                "validation_not_ready",
                (
                    "source integrity and teacher-parameter gates must pass "
                    "before binding approval"
                ),
            )
        )
    if version.status not in {"staging", "approved", "published"}:
        state_blockers.append(
            ApprovalBlocker(
                "invalid_lifecycle_state",
                f"content lifecycle state is {version.status}",
            )
        )
    current_materialization = content_materialization_sha256(db, version.id)
    if (
        version.materialization_sha256 is None
        or version.materialization_sha256 != current_materialization
    ):
        state_blockers.append(
            ApprovalBlocker(
                "content_materialization_mismatch",
                "staged database content no longer matches its bound digest",
            )
        )

    approval_file_sha256 = hashlib.sha256(raw).hexdigest()
    existing_evidence = version.validation_report.get("teacher_approval")
    if (
        isinstance(existing_evidence, dict)
        and existing_evidence.get("approval_file_sha256")
        not in {None, approval_file_sha256}
    ):
        state_blockers.append(
            ApprovalBlocker(
                "approval_record_conflict",
                "a different approval record is already bound to this content version",
            )
        )
    if (
        (
            version.status == "published"
            or (version.status == "approved" and isinstance(existing_evidence, dict))
        )
        and not _runtime_parameter_states_are_canonical(db, version.id)
    ):
        state_blockers.append(
            ApprovalBlocker(
                "runtime_parameter_state_not_canonical",
                (
                    "approved content contains legacy runtime parameter states; "
                    "an audited data migration is required"
                ),
            )
        )
    if state_blockers:
        raise ContentApprovalBlocked(state_blockers)

    if version.status in {"approved", "published"} and isinstance(existing_evidence, dict):
        return ApprovalResult(
            content_version_id=version.id,
            status=version.status,
            teacher_approved=version.teacher_approved,
            approval_file_sha256=approval_file_sha256,
        )

    if version.status != "published":
        _canonicalize_runtime_parameter_states(db, version.id)
    version.materialization_sha256 = content_materialization_sha256(
        db,
        version.id,
    )

    evidence = {
        **payload,
        "approval_file_sha256": approval_file_sha256,
        "approval_file": str(resolved_path),
    }
    version.validation_report = {
        **version.validation_report,
        "teacher_approval": evidence,
    }
    version.teacher_approved = True
    if version.status != "published":
        version.status = "approved"
    db.flush()
    return ApprovalResult(
        content_version_id=version.id,
        status=version.status,
        teacher_approved=version.teacher_approved,
        approval_file_sha256=approval_file_sha256,
    )
