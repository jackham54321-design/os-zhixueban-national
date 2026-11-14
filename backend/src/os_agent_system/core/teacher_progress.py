"""The new identity and disclosure features stay closed until the notice is configured."""
from __future__ import annotations

import re
from hashlib import sha256

from os_agent_system.core.config import Settings

TEACHER_PROGRESS_CONSENT_VERSION = "teacher-progress-v1"


def read_class_learning_notice(settings: Settings) -> str:
    if not settings.learning_notice_only or settings.learning_notice_file is None:
        return ""
    try:
        with settings.learning_notice_file.open("rb") as handle:
            raw = handle.read(32769)
        document = raw.decode("utf-8")
    except (OSError, UnicodeError):
        return ""
    if len(raw) > 32768 or not document.strip():
        return ""
    if settings.environment == "production" and (
        not settings.teacher_final_progress_notice_approved
        or sha256(raw).hexdigest() != settings.learning_notice_sha256
    ):
        return ""
    return document


def teacher_progress_notice_ready(settings: Settings) -> bool:
    ready = bool(
        settings.security_ready
        and settings.pilot_consent_version == TEACHER_PROGRESS_CONSENT_VERSION
        and re.fullmatch(r"[0-9a-f]{64}", settings.teacher_final_progress_policy_sha256)
        and settings.teacher_final_progress_policy_sha256 == settings.pilot_consent_policy_sha256
    )
    if not ready or settings.environment != "production":
        return ready
    notice = settings.resolved_pilot_consent_document
    return bool(
        settings.teacher_final_progress_notice_approved
        and re.search(rf"版本\s*[:\uFF1A]\s*`{TEACHER_PROGRESS_CONSENT_VERSION}`", notice)
        and all(term in notice for term in ("姓名", "学号", "教师", "学习记录", "撤回", "删除"))
        and not any(term in notice for term in ("待确认", "候选稿", "仅供本地演示"))
        and re.search(r"不要求(?:提供)?[^。\n]*(?:姓名|学号)", notice) is None
    )
