from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from os_agent_system.core.config import get_settings, privileged_database_url
from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import ContentVersion, Course
from os_agent_system.modules.content.publisher import (
    ContentReleaseBlocked,
    check_course_path_content_version,
    check_course_path_disable,
    check_course_path_rollback,
    disable_course_path,
    publish_course_path_content_version,
    rollback_course_path_content_version,
)
from os_agent_system.modules.learning.inheritance_orchestration import (
    run_mastery_inheritance_for_current_course,
)
from os_agent_system.modules.release.assessment import (
    ReleaseAuthorizationBlocked,
    validate_release_authorization,
)
from os_agent_system.modules.release.database_api import ReleaseDatabaseError, execute_transition
from os_agent_system.modules.release.prepare_cli import read_receipt


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="os-agent-release",
        description="Check or execute an evidence-bound production content release.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    execute = subparsers.add_parser(
        "execute-prepared", help="Consume an exact prepared receipt through the narrow SQL API",
    )
    execute.add_argument("--prepared-id", required=True)
    execute.add_argument("--receipt", required=True, type=Path)
    execute.add_argument("--request-id", required=True)
    check = subparsers.add_parser(
        "check",
        help="Read and validate every production release gate without publishing",
    )
    check.add_argument("--content-version-id", required=True)
    check.add_argument("--course-id", required=True)
    check.add_argument("--authorization", required=True, type=Path)
    publish = subparsers.add_parser(
        "publish",
        help="Publish only when all evidence and publisher authorization gates pass",
    )
    publish.add_argument("--content-version-id", required=True)
    publish.add_argument("--course-id", required=True)
    publish.add_argument("--authorization", required=True, type=Path)
    check_path = subparsers.add_parser(
        "check-path",
        help="Validate a signed independent course-path release without publishing",
    )
    check_path.add_argument("--content-version-id", required=True)
    check_path.add_argument("--course-id", required=True)
    check_path.add_argument("--path-type", required=True, choices=("exam_408",))
    check_path.add_argument("--authorization", required=True, type=Path)
    publish_path = subparsers.add_parser(
        "publish-path",
        help="Atomically publish and activate an independent course-path version",
    )
    publish_path.add_argument("--content-version-id", required=True)
    publish_path.add_argument("--course-id", required=True)
    publish_path.add_argument("--path-type", required=True, choices=("exam_408",))
    publish_path.add_argument("--authorization", required=True, type=Path)
    check_path_rollback = subparsers.add_parser(
        "check-path-rollback",
        help="Validate a signed course-path rollback without mutation",
    )
    check_path_rollback.add_argument(
        "--target-content-version-id", required=True
    )
    check_path_rollback.add_argument("--course-id", required=True)
    check_path_rollback.add_argument(
        "--path-type", required=True, choices=("exam_408",)
    )
    check_path_rollback.add_argument("--reason", required=True)
    check_path_rollback.add_argument(
        "--authorization", required=True, type=Path
    )
    rollback_path = subparsers.add_parser(
        "rollback-path",
        help="Atomically restore a signed prior independent path version",
    )
    rollback_path.add_argument("--target-content-version-id", required=True)
    rollback_path.add_argument("--course-id", required=True)
    rollback_path.add_argument(
        "--path-type", required=True, choices=("exam_408",)
    )
    rollback_path.add_argument("--reason", required=True)
    rollback_path.add_argument("--authorization", required=True, type=Path)
    check_path_disable = subparsers.add_parser(
        "check-path-disable",
        help="Validate a signed emergency path disable without mutation",
    )
    check_path_disable.add_argument("--course-id", required=True)
    check_path_disable.add_argument(
        "--path-type", required=True, choices=("exam_408",)
    )
    check_path_disable.add_argument("--reason", required=True)
    check_path_disable.add_argument(
        "--authorization", required=True, type=Path
    )
    disable_path = subparsers.add_parser(
        "disable-path",
        help="Atomically retire the active independent path binding",
    )
    disable_path.add_argument("--course-id", required=True)
    disable_path.add_argument(
        "--path-type", required=True, choices=("exam_408",)
    )
    disable_path.add_argument("--reason", required=True)
    disable_path.add_argument("--authorization", required=True, type=Path)
    rollback = subparsers.add_parser(
        "rollback",
        help="Move a course pointer to a published rollback target with an audit reason",
    )
    rollback.add_argument("--course-id", required=True)
    rollback.add_argument("--target-content-version-id", required=True)
    rollback.add_argument("--actor-id", required=True)
    rollback.add_argument("--reason", required=True)
    inheritance = subparsers.add_parser(
        "inherit-mastery",
        help="Explicitly derive safe mastery baselines for one current course version",
    )
    inheritance.add_argument("--course-id", required=True)
    inheritance.add_argument("--source-content-version-id", required=True)
    inheritance.add_argument("--target-content-version-id", required=True)
    inheritance.add_argument("--actor-id", required=True)
    inheritance.add_argument("--rule-version", required=True)
    return parser


def _blocked(code: str, error: Exception) -> None:
    if isinstance(error, (ContentReleaseBlocked, ReleaseAuthorizationBlocked)):
        blockers = [
            {"code": blocker.code, "message": blocker.message}
            for blocker in error.blockers
        ]
    elif isinstance(error, ReleaseDatabaseError):
        blockers = [{"code": error.code, "message": "prepared transition was rejected"}]
    else:
        blockers = [{"code": code, "message": str(error)}]
    print(
        json.dumps(
            {"status": "blocked", "blockers": blockers},
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    sys.exit(2)


def main() -> None:
    arguments = build_parser().parse_args()
    settings = get_settings()
    if settings.environment != "production":
        _blocked(
            "release_environment_invalid",
            ValueError("release CLI requires OS_AGENT_ENVIRONMENT=production"),
        )
    if arguments.command in {
        "publish",
        "publish-path",
        "rollback-path",
        "disable-path",
        "rollback",
        "inherit-mastery",
    }:
        _blocked(
            "release_transition_disabled_pending_narrow_api",
            ValueError(
                "production transition commands are disabled in the "
                "teacher-review release; activate only through a reviewed "
                "prepared SECURITY DEFINER transition API"
            ),
        )
    database = Database(privileged_database_url(settings, "release"))
    try:
        if arguments.command == "execute-prepared":
            payload, raw = read_receipt(arguments.receipt)
            if payload.get("prepared_id") != arguments.prepared_id:
                raise ValueError("receipt is not bound to the requested prepared ID")
            with database.session_factory.begin() as session:
                result = execute_transition(
                    session, prepared_id=arguments.prepared_id,
                    receipt_sha256=hashlib.sha256(raw).hexdigest(),
                    request_id=arguments.request_id,
                )
        elif arguments.command == "check":
            with database.session_factory() as session:
                version = session.get(ContentVersion, arguments.content_version_id)
                if version is None:
                    raise LookupError("content version does not exist")
                course = session.get(Course, arguments.course_id)
                if course is None:
                    raise LookupError("course does not exist")
                evidence = validate_release_authorization(
                    arguments.authorization,
                    version,
                    course_id=arguments.course_id,
                    require_live_runtime=True,
                )
            result = {
                "status": "ready",
                "course_id": arguments.course_id,
                "content_version_id": arguments.content_version_id,
                "release_id": evidence.release_id,
                "authorization_file_sha256": evidence.authorization_file_sha256,
                "expires_at": evidence.expires_at.isoformat(),
                "mutation_performed": False,
            }
        elif arguments.command == "check-path":
            with database.session_factory() as session:
                preflight = check_course_path_content_version(
                    session,
                    arguments.content_version_id,
                    None,
                    course_id=arguments.course_id,
                    path_type=arguments.path_type,
                    authorization_path=arguments.authorization,
                    require_live_runtime=True,
                )
                evidence = preflight.authorization
            result = {
                "status": "ready",
                "course_id": arguments.course_id,
                "path_type": arguments.path_type,
                "content_version_id": arguments.content_version_id,
                "release_id": evidence.release_id,
                "authorization_file_sha256": evidence.authorization_file_sha256,
                "expires_at": evidence.expires_at.isoformat(),
                "mutation_performed": False,
            }
        elif arguments.command == "check-path-rollback":
            with database.session_factory() as session:
                rollback_preflight = check_course_path_rollback(
                    session,
                    target_content_version_id=(
                        arguments.target_content_version_id
                    ),
                    actor_id=None,
                    course_id=arguments.course_id,
                    path_type=arguments.path_type,
                    reason=arguments.reason,
                    authorization_path=arguments.authorization,
                    require_live_runtime=True,
                )
            result = {
                "status": "ready",
                "course_id": arguments.course_id,
                "path_type": arguments.path_type,
                "current_content_version_id": (
                    rollback_preflight.active_binding.content_version_id
                ),
                "target_content_version_id": (
                    arguments.target_content_version_id
                ),
                "release_id": rollback_preflight.authorization.release_id,
                "authorization_file_sha256": (
                    rollback_preflight.authorization.authorization_file_sha256
                ),
                "expires_at": (
                    rollback_preflight.authorization.expires_at.isoformat()
                ),
                "mutation_performed": False,
            }
        elif arguments.command == "check-path-disable":
            with database.session_factory() as session:
                disable_preflight = check_course_path_disable(
                    session,
                    actor_id=None,
                    course_id=arguments.course_id,
                    path_type=arguments.path_type,
                    reason=arguments.reason,
                    authorization_path=arguments.authorization,
                    require_live_runtime=True,
                )
            result = {
                "status": "ready",
                "course_id": arguments.course_id,
                "path_type": arguments.path_type,
                "current_content_version_id": (
                    disable_preflight.active_version.id
                ),
                "release_id": disable_preflight.authorization.release_id,
                "authorization_file_sha256": (
                    disable_preflight.authorization.authorization_file_sha256
                ),
                "expires_at": (
                    disable_preflight.authorization.expires_at.isoformat()
                ),
                "mutation_performed": False,
            }
        elif arguments.command == "publish":
            _blocked(
                "course_pointer_release_unsupported",
                ValueError(
                    "the least-privilege release role cannot mutate the course "
                    "pointer; use a reviewed SECURITY DEFINER operation before "
                    "enabling this command"
                ),
            )
        elif arguments.command == "publish-path":
            with database.session_factory.begin() as session:
                published = publish_course_path_content_version(
                    session,
                    arguments.content_version_id,
                    None,
                    course_id=arguments.course_id,
                    path_type=arguments.path_type,
                    authorization_path=arguments.authorization,
                    require_live_runtime=True,
                )
            assert published.published_at is not None
            result = {
                "status": published.status,
                "course_id": arguments.course_id,
                "path_type": arguments.path_type,
                "content_version_id": published.id,
                "published_at": published.published_at.isoformat(),
                "publisher_id": published.published_by,
            }
        elif arguments.command == "rollback-path":
            with database.session_factory.begin() as session:
                binding = rollback_course_path_content_version(
                    session,
                    target_content_version_id=(
                        arguments.target_content_version_id
                    ),
                    actor_id=None,
                    course_id=arguments.course_id,
                    path_type=arguments.path_type,
                    reason=arguments.reason,
                    authorization_path=arguments.authorization,
                    require_live_runtime=True,
                )
            result = {
                "status": "rolled_back",
                "course_id": binding.course_id,
                "path_type": binding.path_type,
                "current_content_version_id": binding.content_version_id,
                "rolled_back": True,
                "actor_id": binding.bound_by_user_id,
            }
        elif arguments.command == "disable-path":
            with database.session_factory.begin() as session:
                binding = disable_course_path(
                    session,
                    actor_id=None,
                    course_id=arguments.course_id,
                    path_type=arguments.path_type,
                    reason=arguments.reason,
                    authorization_path=arguments.authorization,
                    require_live_runtime=True,
                )
            result = {
                "status": "disabled",
                "course_id": binding.course_id,
                "path_type": binding.path_type,
                "disabled_content_version_id": binding.content_version_id,
                "disabled": True,
            }
        elif arguments.command == "rollback":
            _blocked(
                "course_pointer_rollback_unsupported",
                ValueError(
                    "the least-privilege release role cannot mutate the course "
                    "pointer; use a reviewed SECURITY DEFINER operation before "
                    "enabling this command"
                ),
            )
        elif arguments.command == "inherit-mastery":
            with database.session_factory.begin() as session:
                batch = run_mastery_inheritance_for_current_course(
                    session,
                    actor_id=arguments.actor_id,
                    course_id=arguments.course_id,
                    source_content_version_id=arguments.source_content_version_id,
                    target_content_version_id=arguments.target_content_version_id,
                    rule_version=arguments.rule_version,
                )
            result = {
                "status": "completed",
                "run_id": batch.run_id,
                "course_id": arguments.course_id,
                "source_content_version_id": arguments.source_content_version_id,
                "target_content_version_id": arguments.target_content_version_id,
                "rule_version": arguments.rule_version,
                "eligible_learner_count": batch.eligible_learner_count,
                "inherited_count": batch.inherited_count,
                "review_required_count": batch.review_required_count,
                "preserved_count": batch.preserved_count,
                "replayed": batch.replayed,
            }
        else:
            raise AssertionError(f"Unexpected command: {arguments.command}")
    except (
        ContentReleaseBlocked,
        LookupError,
        OSError,
        ReleaseAuthorizationBlocked,
        ReleaseDatabaseError,
        ValueError,
    ) as error:
        _blocked("release_command_failed", error)
    except SQLAlchemyError:
        _blocked("release_database_unavailable", ValueError("release database unavailable"))
    finally:
        database.engine.dispose()
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str))


if __name__ == "__main__":
    main()
