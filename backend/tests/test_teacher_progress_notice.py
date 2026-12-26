from __future__ import annotations

from types import SimpleNamespace

from os_agent_system.core.teacher_progress import (
    TEACHER_PROGRESS_CONSENT_VERSION,
    teacher_progress_notice_ready,
)


def test_production_notice_requires_approval_current_version_and_relevant_fields() -> None:
    settings = SimpleNamespace(
        security_ready=True, environment="production", teacher_final_progress_notice_approved=False,
        pilot_consent_version=TEACHER_PROGRESS_CONSENT_VERSION,
        teacher_final_progress_policy_sha256="a" * 64, pilot_consent_policy_sha256="a" * 64,
        resolved_pilot_consent_document=(
            "版本\uFF1A`teacher-progress-v1`\n姓名、学号、教师、学习记录、撤回、删除"
        ),
    )
    assert not teacher_progress_notice_ready(settings)
    settings.teacher_final_progress_notice_approved = True
    assert teacher_progress_notice_ready(settings)
    settings.resolved_pilot_consent_document += "，保留期限待确认"
    assert not teacher_progress_notice_ready(settings)
    settings.resolved_pilot_consent_document = (
        "版本\uFF1A`teacher-progress-v1`\n系统不要求提供姓名、学号。教师学习记录撤回删除"
    )
    assert not teacher_progress_notice_ready(settings)
