from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from os_agent_system.core.config import get_settings, privileged_database_url
from os_agent_system.core.database import Database
from os_agent_system.modules.identity.deletion import (
    build_deletion_plan,
    build_deletion_queue,
    mark_deletion_completed,
    write_deletion_plan,
)
from os_agent_system.modules.identity.provisioning import (
    activate_access_token,
    disable_participant_access,
    prepare_preview_participant,
    prepare_release_actor,
    prepare_student_participant,
    prepare_teacher_operator,
    revoke_access_token,
    write_participant_credentials,
    write_release_actor_receipt,
)
from os_agent_system.modules.identity.roster_import import (
    RosterImportError,
    import_roster,
    read_roster_file,
)

ACCESS_CONTROL_REASON_CODES = (
    "credential_exposure",
    "operator_emergency",
    "participant_exit",
    "pilot_access_end",
)


def _bounded_expiry_days(value: str) -> int:
    days = int(value)
    if not 1 <= days <= 90:
        raise argparse.ArgumentTypeError("must be between 1 and 90")
    return days


def _bounded_operator_expiry_days(value: str) -> int:
    days = int(value)
    if not 1 <= days <= 30:
        raise argparse.ArgumentTypeError("must be between 1 and 30")
    return days


def _canonical_uuid(value: str) -> str:
    try:
        parsed = UUID(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a canonical UUID") from error
    if str(parsed) != value:
        raise argparse.ArgumentTypeError("must be a canonical UUID")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="os-agent-admin",
        description="Provision privacy-minimized pilot identities without printing secrets.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    roster = subparsers.add_parser("import-roster", help="Validate or append a course roster")
    roster.add_argument("--course-id", required=True, type=_canonical_uuid)
    roster.add_argument("--file", required=True, type=Path)
    roster.add_argument("--sheet")
    roster.add_argument("--apply", action="store_true", help="Insert new entries after validation")
    provision = subparsers.add_parser(
        "provision-student",
        help="Create an anonymous student identity and an exclusive 0600 credential file",
    )
    provision.add_argument("--course-code", required=True)
    provision.add_argument("--course-title", required=True)
    provision.add_argument("--cohort-code")
    provision.add_argument("--token-label", required=True)
    provision.add_argument("--expires-days", type=_bounded_expiry_days, default=14)
    provision.add_argument("--credential-output", required=True, type=Path)
    preview = subparsers.add_parser(
        "provision-preview",
        help=(
            "Create an anonymous student identity bound to one exact "
            "approved content version"
        ),
    )
    preview.add_argument("--course-code", required=True)
    preview.add_argument("--course-title", required=True)
    preview.add_argument("--cohort-code")
    preview.add_argument("--content-version-id", required=True, type=_canonical_uuid)
    preview.add_argument("--token-label", required=True)
    preview.add_argument("--expires-days", type=_bounded_expiry_days, default=14)
    preview.add_argument("--credential-output", required=True, type=Path)
    teacher = subparsers.add_parser(
        "provision-teacher",
        help="Create a course-scoped teacher identity and exclusive 0600 credential file",
    )
    teacher.add_argument("--course-code", required=True)
    teacher.add_argument("--course-title", required=True)
    teacher.add_argument("--token-label", required=True)
    teacher.add_argument(
        "--expires-days",
        type=_bounded_operator_expiry_days,
        default=7,
    )
    teacher.add_argument("--credential-output", required=True, type=Path)
    release_actor = subparsers.add_parser(
        "provision-release-actor",
        help=(
            "Create a non-login system release actor and an exclusive 0600 receipt"
        ),
    )
    release_actor.add_argument("--label", required=True)
    release_actor.add_argument("--receipt-output", required=True, type=Path)
    deletion_plan = subparsers.add_parser(
        "deletion-plan",
        help="Create a read-only 0600 deletion impact plan for a pending request",
    )
    deletion_plan.add_argument("--request-id", required=True)
    deletion_plan.add_argument("--output", required=True, type=Path)
    deletion_queue = subparsers.add_parser(
        "deletion-queue",
        help="Report pending and overdue seven-day deletion requests",
    )
    deletion_queue.add_argument("--output", type=Path)
    deletion_complete = subparsers.add_parser(
        "deletion-verify-complete",
        help=(
            "Mark a request complete only after external manual erasure leaves "
            "no participant rows"
        ),
    )
    deletion_complete.add_argument("--request-id", required=True)
    deletion_complete.add_argument("--evidence", required=True, type=Path)
    revoke_token = subparsers.add_parser(
        "revoke-token",
        help="Immediately revoke one access token and write an audit event",
    )
    revoke_token.add_argument("--access-token-id", required=True)
    revoke_token.add_argument(
        "--reason-code",
        required=True,
        choices=ACCESS_CONTROL_REASON_CODES,
    )
    disable_participant = subparsers.add_parser(
        "disable-participant",
        help="Disable one student participant and revoke all active tokens",
    )
    disable_participant.add_argument("--participant-id", required=True)
    disable_participant.add_argument(
        "--reason-code",
        required=True,
        choices=ACCESS_CONTROL_REASON_CODES,
    )
    return parser


def _run_deletion_plan(request_id: str, output: Path) -> None:
    settings = get_settings()
    database = Database(privileged_database_url(settings, "privacy"))
    try:
        with database.session_factory.begin() as session:
            plan = build_deletion_plan(session, request_id)
        write_deletion_plan(output, plan)
    except (FileExistsError, FileNotFoundError, LookupError, OSError, ValueError) as error:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "code": "deletion_plan_failed",
                    "error_type": type(error).__name__,
                    "message": str(error),
                },
                ensure_ascii=False,
            )
        )
        sys.exit(2)
    finally:
        database.engine.dispose()
    print(
        json.dumps(
            {
                "status": "review_required",
                "request_id": request_id,
                "irreversible_action_performed": False,
                "output": str(output.resolve()),
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )


def _run_deletion_queue(output: Path | None) -> None:
    settings = get_settings()
    database = Database(privileged_database_url(settings, "privacy"))
    try:
        with database.session_factory() as session:
            queue = build_deletion_queue(session)
        if output is not None:
            write_deletion_plan(output, queue)
    finally:
        database.engine.dispose()
    print(
        json.dumps(
            {
                "status": queue["status"],
                "pending_count": queue["pending_count"],
                "overdue_count": queue["overdue_count"],
                "output": str(output.resolve()) if output is not None else None,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    if queue["overdue_count"]:
        sys.exit(3)


def _run_deletion_verify_complete(
    request_id: str,
    evidence: Path,
) -> None:
    settings = get_settings()
    database = Database(privileged_database_url(settings, "privacy"))
    try:
        with database.session_factory.begin() as session:
            request = mark_deletion_completed(
                session,
                request_id,
                evidence_path=evidence,
            )
    finally:
        database.engine.dispose()
    print(
        json.dumps(
            {
                "status": request.status,
                "request_id": request.id,
                "completed_at": (
                    request.completed_at.astimezone(UTC).isoformat()
                    if request.completed_at is not None
                    else None
                ),
                "destructive_action_performed_by_command": False,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


def _run_provision_identity(arguments: argparse.Namespace) -> None:
    settings = get_settings()
    token_pepper = settings.resolved_auth_token_pepper
    if not token_pepper:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "code": "authentication_not_configured",
                    "message": "Configure OS_AGENT_AUTH_TOKEN_PEPPER_FILE first.",
                },
                ensure_ascii=False,
            )
        )
        sys.exit(2)

    database = Database(privileged_database_url(settings, "admin"))
    try:
        with database.session_factory.begin() as session:
            if arguments.command == "provision-student":
                credential = prepare_student_participant(
                    session,
                    course_code=arguments.course_code,
                    course_title=arguments.course_title,
                    cohort_code=arguments.cohort_code,
                    token_label=arguments.token_label,
                    expires_at=datetime.now(UTC)
                    + timedelta(days=arguments.expires_days),
                    token_pepper=token_pepper,
                )
            elif arguments.command == "provision-preview":
                credential = prepare_preview_participant(
                    session,
                    course_code=arguments.course_code,
                    course_title=arguments.course_title,
                    cohort_code=arguments.cohort_code,
                    content_version_id=arguments.content_version_id,
                    token_label=arguments.token_label,
                    expires_at=datetime.now(UTC)
                    + timedelta(days=arguments.expires_days),
                    token_pepper=token_pepper,
                )
            else:
                credential = prepare_teacher_operator(
                    session,
                    course_code=arguments.course_code,
                    course_title=arguments.course_title,
                    token_label=arguments.token_label,
                    expires_at=datetime.now(UTC)
                    + timedelta(days=arguments.expires_days),
                    token_pepper=token_pepper,
                )
        write_participant_credentials(arguments.credential_output, credential)
        with database.session_factory.begin() as session:
            activate_access_token(session, credential.access_token_id)
    except (FileExistsError, FileNotFoundError, OSError, ValueError) as error:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "code": "participant_provisioning_failed",
                    "error_type": type(error).__name__,
                    "message": str(error),
                },
                ensure_ascii=False,
            )
        )
        sys.exit(2)
    finally:
        database.engine.dispose()

    print(
        json.dumps(
            {
                "status": "active",
                "participant_id": credential.user_id,
                "access_token_id": credential.access_token_id,
                "course_code": credential.course_code,
                "role_code": credential.role_code,
                "expires_at": credential.expires_at.astimezone(UTC).isoformat(),
                "credential_output": str(arguments.credential_output.resolve()),
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )


def _run_provision_release_actor(arguments: argparse.Namespace) -> None:
    settings = get_settings()
    database = Database(privileged_database_url(settings, "admin"))
    try:
        with database.session_factory.begin() as session:
            actor = prepare_release_actor(session, label=arguments.label)
        write_release_actor_receipt(arguments.receipt_output, actor)
    except (FileExistsError, FileNotFoundError, OSError, ValueError) as error:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "code": "release_actor_provisioning_failed",
                    "error_type": type(error).__name__,
                    "message": str(error),
                },
                ensure_ascii=False,
            )
        )
        sys.exit(2)
    finally:
        database.engine.dispose()
    print(
        json.dumps(
            {
                "status": "active",
                "release_actor_id": actor.user_id,
                "external_subject": actor.external_subject,
                "login_token_created": False,
                "receipt_output": str(arguments.receipt_output.resolve()),
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )


def _run_access_control(arguments: argparse.Namespace) -> None:
    settings = get_settings()
    database = Database(privileged_database_url(settings, "admin"))
    try:
        with database.session_factory.begin() as session:
            if arguments.command == "revoke-token":
                changed = revoke_access_token(
                    session,
                    arguments.access_token_id,
                    reason_code=arguments.reason_code,
                )
                result = {
                    "status": "revoked" if changed else "already_revoked",
                    "access_token_id": arguments.access_token_id,
                }
            else:
                revoked_count = disable_participant_access(
                    session,
                    arguments.participant_id,
                    reason_code=arguments.reason_code,
                )
                result = {
                    "status": "disabled",
                    "participant_id": arguments.participant_id,
                    "revoked_token_count": revoked_count,
                }
    except (LookupError, ValueError) as error:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "code": "access_control_failed",
                    "error_type": type(error).__name__,
                    "message": str(error),
                },
                ensure_ascii=False,
            )
        )
        sys.exit(2)
    finally:
        database.engine.dispose()
    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )


def main() -> None:
    arguments = build_parser().parse_args()
    if arguments.command == "import-roster":
        database = None
        try:
            rows = read_roster_file(arguments.file, sheet=arguments.sheet)
            settings = get_settings()
            database = Database(privileged_database_url(settings, "admin"))
            with database.session_factory.begin() as session:
                result = import_roster(
                    session, course_id=arguments.course_id, rows=rows, apply=arguments.apply
                )
            print(json.dumps(result, ensure_ascii=False))
        except RosterImportError as error:
            print(json.dumps({"status": "blocked", "code": str(error)}, ensure_ascii=False))
            sys.exit(2)
        except Exception as error:
            print(json.dumps({"status": "blocked", "error_type": type(error).__name__},
                             ensure_ascii=False))
            sys.exit(2)
        finally:
            if database is not None:
                database.engine.dispose()
        return
    if arguments.command == "deletion-plan":
        _run_deletion_plan(arguments.request_id, arguments.output)
        return
    if arguments.command == "deletion-queue":
        _run_deletion_queue(arguments.output)
        return
    if arguments.command == "deletion-verify-complete":
        _run_deletion_verify_complete(
            arguments.request_id,
            arguments.evidence,
        )
        return
    if arguments.command in {
        "provision-student",
        "provision-preview",
        "provision-teacher",
    }:
        _run_provision_identity(arguments)
        return
    if arguments.command == "provision-release-actor":
        _run_provision_release_actor(arguments)
        return
    if arguments.command in {"revoke-token", "disable-participant"}:
        _run_access_control(arguments)
        return
    raise AssertionError(f"Unexpected command: {arguments.command}")


if __name__ == "__main__":
    main()
