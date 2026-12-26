from __future__ import annotations

from os_agent_system.modules.content.models import ContentVersion


def is_wangdao_408_content_version(version: ContentVersion) -> bool:
    return isinstance((version.validation_report or {}).get("wangdao_408"), dict)


def wangdao_408_redistribution_rights_verified(
    version: ContentVersion,
) -> bool:
    report = version.validation_report or {}
    if not is_wangdao_408_content_version(version):
        return True
    release_policy = report.get("release_policy")
    if not isinstance(release_policy, dict):
        return False
    return release_policy.get("redistribution_rights") == "verified"


def is_original_408_pilot_content_version(version: ContentVersion) -> bool:
    origin = (version.validation_report or {}).get("content_origin")
    return (
        isinstance(origin, dict)
        and origin.get("kind") == "original"
        and origin.get("course_path") == "exam_408"
        and origin.get("scope") == "process_threads_pilot"
    )


def is_original_408_full_content_version(version: ContentVersion) -> bool:
    origin = (version.validation_report or {}).get("content_origin")
    return (
        isinstance(origin, dict)
        and origin.get("kind") == "original"
        and origin.get("course_path") == "exam_408"
        and origin.get("scope") == "full_operating_system_course"
    )


def is_original_408_content_version(version: ContentVersion) -> bool:
    return is_original_408_pilot_content_version(
        version
    ) or is_original_408_full_content_version(version)


def original_408_rights_verified(version: ContentVersion) -> bool:
    if not is_original_408_content_version(version):
        return False
    origin = (version.validation_report or {}).get("content_origin")
    return isinstance(origin, dict) and origin.get("rights_status") == "owned"


def is_exam_408_path_content_version(version: ContentVersion) -> bool:
    return is_wangdao_408_content_version(
        version
    ) or is_original_408_content_version(version)


def content_redistribution_rights_verified(version: ContentVersion) -> bool:
    if is_original_408_content_version(version):
        return original_408_rights_verified(version)
    return wangdao_408_redistribution_rights_verified(version)
