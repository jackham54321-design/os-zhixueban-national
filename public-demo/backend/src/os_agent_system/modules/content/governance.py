from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from os_agent_system.modules.ai.gateway import ModelGateway, ModelRequest
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.content.models import (
    ContentRevisionHandoffBinding,
    ContentVersion,
    Course,
    KnowledgePoint,
    LearningStage,
    StageBlueprint,
)

GOVERNANCE_REPORT_KEY = "_content_governance_v1"
GOVERNANCE_REVIEWER_PURPOSE = "content_governance_reviewer"
GOVERNANCE_CHALLENGER_PURPOSE = "content_governance_challenger"
GOVERNANCE_REVIEWER_PROMPT_VERSION = "content-governance-reviewer-v1"
GOVERNANCE_CHALLENGER_PROMPT_VERSION = "content-governance-challenger-v1"


class ContentGovernanceBlocked(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _parse_verdict(text: str) -> str:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return "invalid"
    if not isinstance(payload, dict):
        return "invalid"
    verdict = payload.get("verdict")
    if verdict in {"pass", "fail"}:
        return str(verdict)
    return "invalid"


def _count_or_isolate(
    isolated: list[dict[str, str]],
    *,
    code: str,
    run: Callable[[], int],
) -> int | None:
    try:
        return int(run())
    except Exception as error:
        isolated.append({"code": code, "message": type(error).__name__})
        return None


def _deterministic_checks(session: Session, version: ContentVersion) -> dict[str, Any]:
    isolated: list[dict[str, str]] = []
    counts: dict[str, int] = {}
    point_count = _count_or_isolate(
        isolated,
        code="knowledge_point_count_failed",
        run=lambda: session.scalar(
            select(func.count()).select_from(KnowledgePoint).where(
                KnowledgePoint.content_version_id == version.id,
                KnowledgePoint.review_status == "approved",
            )
        )
        or 0,
    )
    if point_count is not None:
        counts["approved_knowledge_points"] = point_count
    stage_count = _count_or_isolate(
        isolated,
        code="stage_count_failed",
        run=lambda: session.scalar(
            select(func.count())
            .select_from(LearningStage)
            .join(StageBlueprint, StageBlueprint.stage_id == LearningStage.id)
            .where(
                LearningStage.content_version_id == version.id,
                LearningStage.parameter_status == "approved",
                StageBlueprint.content_version_id == version.id,
                StageBlueprint.parameter_status == "approved",
            )
        )
        or 0,
    )
    if stage_count is not None:
        counts["approved_stages"] = stage_count
    ready = version.validation_status == "ready" and version.status in {
        "staging",
        "approved",
        "published",
    }
    if not ready:
        isolated.append(
            {
                "code": "version_not_ready",
                "message": f"{version.status}/{version.validation_status}",
            }
        )
    return {"counts": counts, "isolated_exceptions": isolated, "ready": ready}


def _fallback_published_version_id(
    session: Session,
    version: ContentVersion,
) -> str | None:
    bindings = list(
        session.scalars(
            select(ContentRevisionHandoffBinding).where(
                ContentRevisionHandoffBinding.content_version_id == version.id
            )
        )
    )
    for binding in bindings:
        course = session.get(Course, binding.course_id)
        if course is None or course.current_content_version_id in {None, version.id}:
            continue
        current = session.get(ContentVersion, course.current_content_version_id)
        if current is not None and current.status == "published":
            return current.id
    published = session.scalar(
        select(ContentVersion)
        .where(
            ContentVersion.status == "published",
            ContentVersion.id != version.id,
        )
        .order_by(ContentVersion.published_at.desc(), ContentVersion.id.desc())
        .limit(1)
    )
    return published.id if published is not None else None


def _review_prompt(role: str, summary: dict[str, Any]) -> str:
    return (
        f"你是内容治理{role}。只根据给定摘要判断候选内容版本能否进入教师审批前的自动治理。"
        "不得批准教师参数，不得发布。只返回 JSON:"
        '{"verdict":"pass"} 或 {"verdict":"fail"}。\n'
        f"摘要: {json.dumps(summary, ensure_ascii=False, sort_keys=True)}"
    )


def govern_content_version(
    session: Session,
    content_version_id: str,
    gateway: ModelGateway,
) -> dict[str, Any]:
    version = session.get(ContentVersion, content_version_id)
    if version is None:
        raise ContentGovernanceBlocked(
            "content_version_not_found",
            "content version does not exist",
        )
    if version.teacher_approved:
        raise ContentGovernanceBlocked(
            "teacher_approval_already_present",
            "automatic governance must not overwrite teacher approval",
        )

    if version.status == "published":
        raise ContentGovernanceBlocked(
            "published_content_immutable",
            "automatic governance cannot rewrite a published pending-review version",
        )

    deterministic = _deterministic_checks(session, version)
    binding_ids = [
        binding.id
        for binding in session.scalars(
            select(ContentRevisionHandoffBinding).where(
                ContentRevisionHandoffBinding.content_version_id == version.id
            )
        )
    ]

    reviews: dict[str, Any] = {}
    isolated = list(deterministic["isolated_exceptions"])
    for purpose, prompt_version, role in (
        (
            GOVERNANCE_REVIEWER_PURPOSE,
            GOVERNANCE_REVIEWER_PROMPT_VERSION,
            "主审",
        ),
        (
            GOVERNANCE_CHALLENGER_PURPOSE,
            GOVERNANCE_CHALLENGER_PROMPT_VERSION,
            "挑战者",
        ),
    ):
        try:
            response = gateway.generate(
                ModelRequest(
                    purpose=purpose,
                    prompt_version=prompt_version,
                    input_text=_review_prompt(role, deterministic["counts"]),
                )
            )
            verdict = _parse_verdict(response.text)
            reviews[purpose] = {
                "verdict": verdict,
                "provider": response.provider,
                "model_name": response.model_name,
            }
            if verdict != "pass":
                isolated.append(
                    {
                        "code": f"{purpose}_not_passed",
                        "message": verdict,
                    }
                )
        except ModelGatewayError as error:
            isolated.append({"code": error.code, "message": purpose})
            reviews[purpose] = {"verdict": "error", "error_code": error.code}
        except Exception as error:
            isolated.append(
                {"code": f"{purpose}_failed", "message": type(error).__name__}
            )
            reviews[purpose] = {"verdict": "error", "error_code": type(error).__name__}

    passed = (
        bool(deterministic["ready"])
        and not isolated
        and all(item.get("verdict") == "pass" for item in reviews.values())
        and len(reviews) == 2
    )
    report = {
        "status": "passed" if passed else "failed",
        "teacher_approved": False,
        "consumed_handoff_binding_ids": binding_ids,
        "fallback_published_version_id": _fallback_published_version_id(
            session,
            version,
        ),
        "deterministic": deterministic,
        "reviews": reviews,
        "isolated_exceptions": isolated,
    }
    validation_report = dict(version.validation_report or {})
    validation_report[GOVERNANCE_REPORT_KEY] = report
    version.validation_report = validation_report
    flag_modified(version, "validation_report")
    return report
