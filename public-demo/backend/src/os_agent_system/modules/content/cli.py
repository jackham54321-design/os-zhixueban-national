from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from os_agent_system.core.config import get_settings, privileged_database_url
from os_agent_system.core.database import Database
from os_agent_system.modules.ai.gateway import DisabledModelGateway
from os_agent_system.modules.content.access import (
    PreviewBindingBlocked,
    bind_course_current_teacher_review,
    bind_course_path_teacher_review,
)
from os_agent_system.modules.content.approval import (
    ContentApprovalBlocked,
    apply_teacher_approval,
)
from os_agent_system.modules.content.governance import (
    ContentGovernanceBlocked,
    govern_content_version,
)
from os_agent_system.modules.content.importer import (
    ContentImportBlocked,
    stage_content_package,
)
from os_agent_system.modules.content.revision_handoffs import (
    ContentRevisionHandoffBindingBlocked,
    HandoffBindingBlocker,
    bind_staged_content_revision_handoff,
)
from os_agent_system.modules.content.validator import validate_content_package


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="os-agent-data",
        description="Validate versioned course content without modifying the source package.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate = subparsers.add_parser("validate", help="Run the read-only release gates")
    validate.add_argument("--workbook", required=True, type=Path)
    validate.add_argument("--assets", required=True, type=Path)
    validate.add_argument("--output", type=Path)
    stage = subparsers.add_parser(
        "stage",
        help="Validate and stage the package in the configured database without publishing it",
    )
    stage.add_argument("--workbook", required=True, type=Path)
    stage.add_argument("--assets", required=True, type=Path)
    stage.add_argument("--label", required=True)
    stage.add_argument("--course-id")
    stage.add_argument("--revision-review-key")
    stage.add_argument("--operator-user-id")
    approve = subparsers.add_parser(
        "approve",
        help="Bind a complete teacher approval record to a validated staged version",
    )
    approve.add_argument("--approval", required=True, type=Path)
    approve.add_argument("--teacher-user-id")
    approve.add_argument("--request-id")
    govern = subparsers.add_parser(
        "govern",
        help="Run automatic dual-role content governance without teacher approval",
    )
    govern.add_argument("--content-version-id", required=True)
    bind_review = subparsers.add_parser(
        "bind-review",
        help=(
            "Bind one validation-ready original exam-408 version as the "
            "database-backed online teacher-review draft"
        ),
    )
    bind_review.add_argument("--course-id", required=True)
    bind_review.add_argument("--content-version-id", required=True)
    bind_review.add_argument("--actor-user-id", required=True)
    bind_review.add_argument("--request-id")
    current_review = subparsers.add_parser(
        "bind-current-review",
        help="Bind a staged beginner/final-review candidate without publishing it",
    )
    current_review.add_argument("--course-id", required=True)
    current_review.add_argument("--content-version-id", required=True)
    current_review.add_argument("--actor-user-id", required=True)
    current_review.add_argument("--request-id", required=True)
    return parser


def revision_handoff_cli_binding(
    arguments: argparse.Namespace,
) -> tuple[str, str, str] | None:
    values = (
        arguments.course_id,
        arguments.revision_review_key,
        arguments.operator_user_id,
    )
    present = [bool(value) for value in values]
    if not any(present):
        return None
    if not all(present):
        raise ContentRevisionHandoffBindingBlocked(
            [
                HandoffBindingBlocker(
                    "revision_handoff_cli_incomplete",
                    "course-id, revision-review-key, and operator-user-id must be given together",
                )
            ]
        )
    return values[0], values[1], values[2]


def main() -> None:
    arguments = build_parser().parse_args()
    settings = get_settings()
    if arguments.command in {"bind-review", "bind-current-review"}:
        is_current = arguments.command == "bind-current-review"
        database = Database(privileged_database_url(
            settings, "content_review"
        ))
        try:
            with database.session_factory.begin() as session:
                if is_current:
                    result = bind_course_current_teacher_review(
                        session, course_id=arguments.course_id,
                        content_version_id=arguments.content_version_id,
                        actor_user_id=arguments.actor_user_id,
                        request_id=arguments.request_id,
                    )
                    payload = {
                        "status": "teacher_review_online", "binding_id": result.binding_id,
                        "course_id": arguments.course_id, "path_type": "course_current",
                        "content_version_id": arguments.content_version_id,
                        "binding_status": result.status, "replayed": result.replayed,
                        "teacher_approved": False,
                    }
                else:
                    binding = bind_course_path_teacher_review(
                        session,
                        course_id=arguments.course_id,
                        content_version_id=arguments.content_version_id,
                        actor_user_id=arguments.actor_user_id,
                        request_id=arguments.request_id,
                    )
                    payload = {
                        "status": "teacher_review_online",
                        "binding_id": binding.id,
                        "course_id": binding.course_id,
                        "path_type": binding.path_type,
                        "content_version_id": binding.content_version_id,
                        "binding_status": binding.status,
                        "teacher_approved": False,
                    }
        except PreviewBindingBlocked as error:
            print(
                json.dumps(
                    {
                        "status": "blocked",
                        "blockers": [
                            {"code": item.code, "message": item.message}
                            for item in error.blockers
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            sys.exit(2)
        finally:
            database.engine.dispose()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if arguments.command == "approve":
        database = Database(privileged_database_url(settings, "content_approval"))
        try:
            with database.session_factory.begin() as session:
                approval_result = apply_teacher_approval(
                    session, arguments.approval,
                    teacher_user_id=arguments.teacher_user_id, request_id=arguments.request_id,
                )
        except ContentApprovalBlocked as error:
            print(
                json.dumps(
                    {
                        "status": "blocked",
                        "blockers": [
                            {"code": item.code, "message": item.message}
                            for item in error.blockers
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            sys.exit(2)
        finally:
            database.engine.dispose()
        print(
            json.dumps(
                {
                    "content_version_id": approval_result.content_version_id,
                    "status": approval_result.status,
                    "teacher_approved": approval_result.teacher_approved,
                    "approval_file_sha256": approval_result.approval_file_sha256,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if arguments.command == "stage":
        database = Database(privileged_database_url(settings, "content_admin"))
        try:
            handoff = revision_handoff_cli_binding(arguments)
            with database.session_factory.begin() as session:
                import_result = stage_content_package(
                    session,
                    arguments.workbook,
                    arguments.assets,
                    arguments.label,
                )
                binding_result = None
                if handoff is not None:
                    binding_result = bind_staged_content_revision_handoff(
                        session,
                        course_id=handoff[0],
                        content_version_id=import_result.content_version_id,
                        review_key=handoff[1],
                        operator_user_id=handoff[2],
                    )
        except ContentRevisionHandoffBindingBlocked as error:
            print(
                json.dumps(
                    {
                        "status": "blocked",
                        "blockers": [
                            {"code": item.code, "message": item.message}
                            for item in error.blockers
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            sys.exit(2)
        except ContentImportBlocked as error:
            print(error.report.to_json())
            sys.exit(2)
        finally:
            database.engine.dispose()
        payload = {
            "content_version_id": import_result.content_version_id,
            "created": import_result.created,
            "status": import_result.status,
            "validation_status": import_result.validation_status,
            "counts": import_result.counts,
        }
        if binding_result is not None:
            payload["binding_id"] = binding_result.binding_id
            payload["replayed"] = binding_result.replayed
        print(
            json.dumps(
                payload,
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if arguments.command == "govern":
        database = Database(privileged_database_url(settings, "content_admin"))
        try:
            with database.session_factory.begin() as session:
                governance_report = govern_content_version(
                    session,
                    arguments.content_version_id,
                    DisabledModelGateway(),
                )
        except ContentGovernanceBlocked as error:
            print(
                json.dumps(
                    {
                        "status": "blocked",
                        "code": error.code,
                        "message": error.message,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            sys.exit(2)
        finally:
            database.engine.dispose()
        print(json.dumps(governance_report, ensure_ascii=False, indent=2))
        if governance_report["status"] != "passed":
            sys.exit(2)
        return

    if arguments.command != "validate":
        raise AssertionError(f"Unexpected command: {arguments.command}")

    report = validate_content_package(arguments.workbook, arguments.assets)
    rendered = report.to_json()
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(f"{rendered}\n", encoding="utf-8")
        print(f"report={arguments.output.resolve()}")
    print(f"status={report.status}")
    print(f"source_integrity={report.gates['source_integrity']}")
    print(f"teacher_parameters={report.gates['teacher_parameters']}")
    print(f"runtime_grading={report.gates['runtime_grading']}")
    print(f"retest_pool={report.gates['retest_pool']}")
    print(f"errors={sum(item.severity == 'error' for item in report.findings)}")
    print(f"warnings={sum(item.severity == 'warning' for item in report.findings)}")

    if report.status == "blocked":
        sys.exit(2)


if __name__ == "__main__":
    main()
