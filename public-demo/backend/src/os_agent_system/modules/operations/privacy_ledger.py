from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlsplit

from qcloud_cos import CosConfig, CosS3Client  # type: ignore[import-untyped]
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from os_agent_system.core.config import EXPECTED_PRODUCTION_DATABASE_CLUSTER
from os_agent_system.modules.identity.deletion import (
    build_privacy_tombstone_ledger,
)
from os_agent_system.modules.operations.backup import (
    BUCKET_PATTERN,
    REGION_PATTERN,
    SHA256_PATTERN,
    _append_receipt,
    _read_credential_file,
    _sha256_file,
    _write_exclusive_json,
    download_verified_object,
    upload_encrypted_object,
)
from os_agent_system.modules.operations.restore import load_privacy_ledger

PRIVACY_DATABASE_USER = "os_agent_privacy"
PRIVACY_DATABASE_NAME = "os_agent"
LOCAL_DATABASE_HOSTS = {"127.0.0.1", "::1"}


@dataclass(frozen=True)
class PrivacyLedgerCosConfig:
    bucket: str
    region: str
    object_prefix: str
    runtime_directory: Path
    secret_id_file: Path
    secret_key_file: Path

    def validate(self) -> None:
        prefix = PurePosixPath(self.object_prefix)
        if (
            not BUCKET_PATTERN.fullmatch(self.bucket)
            or not REGION_PATTERN.fullmatch(self.region)
            or prefix.is_absolute()
            or ".." in prefix.parts
            or not prefix.parts
            or not self.runtime_directory.is_dir()
            or not self.secret_id_file.is_file()
            or not self.secret_key_file.is_file()
        ):
            raise ValueError("privacy ledger COS configuration is invalid")


def _cos_client(config: PrivacyLedgerCosConfig) -> CosS3Client:
    return CosS3Client(
        CosConfig(
            Region=config.region,
            SecretId=_read_credential_file(config.secret_id_file),
            SecretKey=_read_credential_file(config.secret_key_file),
            Scheme="https",
        )
    )


def export_privacy_ledger(
    config: PrivacyLedgerCosConfig,
    *,
    database_url: str,
) -> dict[str, object]:
    config.validate()
    _validate_privacy_database_url(database_url)
    created_at = datetime.now(UTC)
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with Session(engine) as session:
            identity = _privacy_database_identity(session)
            _verify_privacy_database_identity(identity)
            ledger = build_privacy_tombstone_ledger(
                session,
                database_identity=identity,
                now=created_at,
            )
    finally:
        engine.dispose()
    export_id = str(ledger["export_id"])
    local_path = config.runtime_directory / f"{export_id}.privacy-ledger.json"
    _write_exclusive_json(local_path, ledger)
    sha256 = _sha256_file(local_path)
    key = (
        f"{config.object_prefix.rstrip('/')}/{created_at:%Y/%m/%d/%H/%M}/"
        f"{export_id}-{secrets.token_hex(4)}.json"
    )
    object_receipt = upload_encrypted_object(
        _cos_client(config),
        bucket=config.bucket,
        key=key,
        local_path=local_path,
        sha256=sha256,
    )
    return {
        "schema_version": 2,
        "status": "verified",
        "source": "independent_privacy_tombstone_export",
        "storage_backend": "standard_cos",
        "export_id": export_id,
        "generated_at": ledger["generated_at"],
        "entry_count": len(ledger["entries"]),
        "source_database_identity": identity,
        "object": object_receipt,
    }


def _validate_privacy_database_url(database_url: str) -> None:
    parsed = urlsplit(database_url)
    if (
        parsed.scheme != "postgresql+psycopg"
        or parsed.password is not None
        or parsed.username != PRIVACY_DATABASE_USER
        or parsed.path.strip("/") != PRIVACY_DATABASE_NAME
        or parsed.fragment
    ):
        raise ValueError("privacy database URL is invalid")
    query = parse_qs(parsed.query, keep_blank_values=True)
    if parsed.hostname is None:
        if set(query) != {"host"} or len(query["host"]) != 1:
            raise ValueError("privacy database URL requires one local socket")
        socket_host = query["host"][0]
        if not Path(socket_host).is_absolute() or "\x00" in socket_host:
            raise ValueError("privacy database socket path is invalid")
    elif (
        parsed.hostname not in LOCAL_DATABASE_HOSTS
        or parsed.port != 5432
        or query
    ):
        raise ValueError(
            "privacy database URL must target local PostgreSQL port 5432"
        )


def _privacy_database_identity(session: Session) -> dict[str, object]:
    row = session.execute(
        text(
            """
            SELECT
                current_database(),
                current_user,
                session_user,
                inet_server_addr()::text,
                inet_server_port(),
                current_setting('cluster_name')
            """
        )
    ).one()
    return {
        "current_database": str(row[0]),
        "current_user": str(row[1]),
        "session_user": str(row[2]),
        "inet_server_addr": None if row[3] is None else str(row[3]),
        "inet_server_port": None if row[4] is None else int(row[4]),
        "cluster_name": str(row[5]),
    }


def _verify_privacy_database_identity(identity: dict[str, object]) -> None:
    if (
        identity.get("current_database") != PRIVACY_DATABASE_NAME
        or identity.get("current_user") != PRIVACY_DATABASE_USER
        or identity.get("session_user") != PRIVACY_DATABASE_USER
        or identity.get("inet_server_port") != 5432
        or identity.get("cluster_name")
        != EXPECTED_PRODUCTION_DATABASE_CLUSTER
    ):
        raise ValueError("privacy database identity is not production-bound")


def fetch_privacy_ledger(
    config: PrivacyLedgerCosConfig,
    *,
    key: str,
    sha256: str,
    output_path: Path,
) -> dict[str, object]:
    config.validate()
    if (
        not key.startswith(f"{config.object_prefix.rstrip('/')}/")
        or not SHA256_PATTERN.fullmatch(sha256)
    ):
        raise ValueError("privacy ledger object binding is invalid")
    object_receipt = download_verified_object(
        _cos_client(config),
        bucket=config.bucket,
        key=key,
        output_path=output_path,
        expected_sha256=sha256,
    )
    ledger = load_privacy_ledger(output_path, sha256)
    return {
        "schema_version": 2,
        "status": "verified",
        "source": "independent_privacy_tombstone_fetch",
        "storage_backend": "standard_cos",
        "export_id": ledger["export_id"],
        "generated_at": ledger["generated_at"],
        "object": object_receipt,
    }


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"missing required environment variable: {name}")
    return value


def _config_from_environment(command: str) -> PrivacyLedgerCosConfig:
    mode = "WRITER" if command == "export" else "READER"
    return PrivacyLedgerCosConfig(
        bucket=_required("OS_AGENT_PRIVACY_LEDGER_COS_BUCKET"),
        region=_required("OS_AGENT_PRIVACY_LEDGER_COS_REGION"),
        object_prefix=os.environ.get(
            "OS_AGENT_PRIVACY_LEDGER_COS_PREFIX",
            "os-agent/privacy-ledgers",
        ).strip(),
        runtime_directory=Path(
            _required("OS_AGENT_PRIVACY_LEDGER_RUNTIME_DIRECTORY")
        ),
        secret_id_file=Path(
            _required(
                f"OS_AGENT_PRIVACY_LEDGER_COS_{mode}_SECRET_ID_FILE"
            )
        ),
        secret_key_file=Path(
            _required(
                f"OS_AGENT_PRIVACY_LEDGER_COS_{mode}_SECRET_KEY_FILE"
            )
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="os-agent-privacy-ledger")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "export",
        help="Upload one immutable ledger checkpoint with writer-only COS access",
    )
    fetch = subparsers.add_parser(
        "fetch",
        help="Fetch one exact receipt-bound checkpoint with reader-only COS access",
    )
    fetch.add_argument("--key", required=True)
    fetch.add_argument("--sha256", required=True)
    fetch.add_argument("--output", required=True, type=Path)
    fetch.add_argument("--receipt-output", required=True, type=Path)
    return parser


def main() -> None:
    arguments = build_parser().parse_args()
    try:
        config = _config_from_environment(arguments.command)
        if arguments.command == "export":
            receipt = export_privacy_ledger(
                config,
                database_url=_required("OS_AGENT_PRIVACY_DATABASE_URL"),
            )
        else:
            receipt = fetch_privacy_ledger(
                config,
                key=arguments.key,
                sha256=arguments.sha256,
                output_path=arguments.output,
            )
            _write_exclusive_json(arguments.receipt_output, receipt)
        receipt_log = os.environ.get(
            "OS_AGENT_PRIVACY_LEDGER_RECEIPT_LOG",
            "",
        ).strip()
        if receipt_log:
            _append_receipt(Path(receipt_log), receipt)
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
    object_evidence = receipt.get("object")
    if not isinstance(object_evidence, dict) or not isinstance(
        object_evidence.get("key"),
        str,
    ):
        raise RuntimeError("privacy ledger receipt object evidence is invalid")
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "source": receipt["source"],
                "export_id": receipt["export_id"],
                "object_key": object_evidence["key"],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
