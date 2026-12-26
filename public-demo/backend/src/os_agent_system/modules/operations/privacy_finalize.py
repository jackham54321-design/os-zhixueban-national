from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from os_agent_system.modules.operations.restore import (
    RestoreConfig,
    _database_identity_evidence,
    _sqlalchemy_database_url,
    _verify_database_identity,
    load_privacy_ledger,
    privacy_ledger_freshness_evidence,
    reconcile_restored_privacy,
    verify_incident_boundary_receipt,
    verify_privacy_fetch_receipt,
    verify_replacement_pepper_file,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="os-agent-restore-finalize",
        description=(
            "Revoke every restored token and verify an independent privacy "
            "tombstone ledger. It never deletes participant data."
        ),
    )
    parser.add_argument("--target-database-url", required=True)
    parser.add_argument("--privacy-ledger", required=True, type=Path)
    parser.add_argument("--privacy-ledger-sha256", required=True)
    parser.add_argument("--privacy-fetch-receipt", required=True, type=Path)
    parser.add_argument("--incident-boundary-receipt", required=True, type=Path)
    parser.add_argument("--replacement-pepper-file", required=True, type=Path)
    parser.add_argument("--receipt-output", required=True, type=Path)
    return parser


def main() -> None:
    arguments = build_parser().parse_args()
    validator = RestoreConfig(
        target_database_url=arguments.target_database_url,
        manifest_path=Path("."),
        dump_path=Path("."),
        pg_restore_path=Path("."),
    )
    try:
        validator.validate_url()
        ledger = load_privacy_ledger(
            arguments.privacy_ledger,
            arguments.privacy_ledger_sha256,
        )
        incident_boundary = verify_incident_boundary_receipt(
            arguments.incident_boundary_receipt
        )
        freshness = privacy_ledger_freshness_evidence(
            ledger,
            failure_observed_at=datetime.fromisoformat(
                str(incident_boundary["failure_observed_at"])
            ),
        )
        fetch_receipt = verify_privacy_fetch_receipt(
            arguments.privacy_fetch_receipt,
            ledger=ledger,
            ledger_sha256=arguments.privacy_ledger_sha256,
        )
        pepper = verify_replacement_pepper_file(
            arguments.replacement_pepper_file
        )
        engine = create_engine(
            _sqlalchemy_database_url(arguments.target_database_url),
            pool_pre_ping=True,
        )
        try:
            with Session(engine) as session, session.begin():
                identity = _database_identity_evidence(session.connection())
                _verify_database_identity(
                    identity,
                    expected_database=validator.target_database_name,
                )
                privacy = reconcile_restored_privacy(session, ledger)
        finally:
            engine.dispose()
        passed = (
            privacy["all_restored_tokens_revoked"]
            and privacy["privacy_reconciliation"] == "passed"
        )
        receipt = {
            "schema_version": 1,
            "status": "passed" if passed else "blocked",
            "checked_at": datetime.now(UTC).isoformat(),
            "target_database": validator.target_database_name,
            "target_database_identity": identity,
            "incident_boundary": incident_boundary,
            "privacy_ledger_sha256": arguments.privacy_ledger_sha256,
            "privacy_ledger_freshness": freshness,
            "privacy_fetch_receipt": fetch_receipt,
            "replacement_auth_pepper": pepper,
            **privacy,
            "isolated_application_readiness": "pending",
            "end_to_end_rto_verified": False,
            "release_gate_eligible": False,
        }
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(arguments.receipt_output, flags, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(
                f"{json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True)}\n"
            )
            handle.flush()
            os.fsync(handle.fileno())
    except Exception as error:
        print(
            json.dumps(
                {
                    "status": "failed",
                    "error_type": type(error).__name__,
                }
            )
        )
        sys.exit(2)
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "release_gate_eligible": False,
                "receipt_output": str(arguments.receipt_output.resolve()),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    if receipt["status"] != "passed":
        sys.exit(3)


if __name__ == "__main__":
    main()
