from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import re
import stat
import sys
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from Crypto.PublicKey import ECC
from Crypto.Signature import eddsa

KEY_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{3,80}$")


@dataclass(frozen=True)
class ReleaseApprovalTrust:
    key_id: str
    approver_id: str
    public_key: Any


def _secure_bytes(
    path: Path,
    *,
    label: str,
    private: bool,
    max_bytes: int = 256 * 1024,
) -> bytes:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ValueError(f"{label} is unreadable") from error
    forbidden_mode = 0o077 if private else 0o022
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_mode & forbidden_mode
        or not 1 <= metadata.st_size <= max_bytes
    ):
        raise ValueError(f"{label} permissions or type are invalid")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            opened = os.fstat(handle.fileno())
            if (
                opened.st_dev != metadata.st_dev
                or opened.st_ino != metadata.st_ino
            ):
                raise ValueError(f"{label} changed during open")
            raw = handle.read(max_bytes + 1)
    except OSError as error:
        raise ValueError(f"{label} is unreadable") from error
    if len(raw) > max_bytes:
        raise ValueError(f"{label} is too large")
    return raw


def load_release_approval_trust(path: Path) -> ReleaseApprovalTrust:
    raw = _secure_bytes(
        path,
        label="release approval trust file",
        private=False,
    )
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("release approval trust file is invalid") from error
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != 1
        or payload.get("source") != "os-agent-release-approval-trust"
        or payload.get("algorithm") != "ed25519"
    ):
        raise ValueError("release approval trust schema is invalid")
    key_id = str(payload.get("key_id", ""))
    approver_id = str(payload.get("approver_id", "")).strip()
    public_key_pem = payload.get("public_key_pem")
    if (
        not KEY_ID_PATTERN.fullmatch(key_id)
        or not approver_id
        or not isinstance(public_key_pem, str)
    ):
        raise ValueError("release approval trust identity is invalid")
    try:
        public_key = ECC.import_key(public_key_pem)
    except (ValueError, TypeError, IndexError) as error:
        raise ValueError("release approval public key is invalid") from error
    if public_key.has_private() or public_key.curve != "Ed25519":
        raise ValueError("release approval trust requires an Ed25519 public key")
    return ReleaseApprovalTrust(
        key_id=key_id,
        approver_id=approver_id,
        public_key=public_key,
    )


def canonical_release_authorization_bytes(
    payload: dict[str, Any],
) -> bytes:
    unsigned = deepcopy(payload)
    authorization = unsigned.get("authorization")
    if not isinstance(authorization, dict):
        raise ValueError("release authorization block is missing")
    authorization.pop("signature", None)
    return json.dumps(
        unsigned,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def sign_release_authorization_payload(
    payload: dict[str, Any],
    *,
    private_key: Any,
    key_id: str,
) -> dict[str, Any]:
    if (
        not KEY_ID_PATTERN.fullmatch(key_id)
        or not private_key.has_private()
        or private_key.curve != "Ed25519"
    ):
        raise ValueError("release approval private key is invalid")
    authorization = payload.get("authorization")
    if not isinstance(authorization, dict):
        raise ValueError("release authorization block is missing")
    signature = eddsa.new(private_key, "rfc8032").sign(
        canonical_release_authorization_bytes(payload)
    )
    authorization["signature"] = {
        "algorithm": "ed25519",
        "key_id": key_id,
        "value_base64": base64.b64encode(signature).decode("ascii"),
    }
    return payload


def verify_release_authorization_signature(
    payload: dict[str, Any],
    *,
    trust_path: Path,
) -> ReleaseApprovalTrust:
    trust = load_release_approval_trust(trust_path)
    authorization = payload.get("authorization")
    signature_block = (
        authorization.get("signature")
        if isinstance(authorization, dict)
        else None
    )
    if (
        not isinstance(authorization, dict)
        or authorization.get("approved_by") != trust.approver_id
        or not isinstance(signature_block, dict)
        or signature_block.get("algorithm") != "ed25519"
        or signature_block.get("key_id") != trust.key_id
    ):
        raise ValueError("release approval signature identity is invalid")
    try:
        signature = base64.b64decode(
            str(signature_block.get("value_base64", "")),
            validate=True,
        )
    except (ValueError, binascii.Error) as error:
        raise ValueError("release approval signature encoding is invalid") from error
    if len(signature) != 64:
        raise ValueError("release approval signature length is invalid")
    try:
        eddsa.new(trust.public_key, "rfc8032").verify(
            canonical_release_authorization_bytes(payload),
            signature,
        )
    except ValueError as error:
        raise ValueError("release approval signature is invalid") from error
    return trust


def _write_exclusive_json(path: Path, payload: dict[str, Any]) -> None:
    if not path.parent.is_dir():
        raise FileNotFoundError("release signing output directory is missing")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(
            f"{json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)}\n"
        )
        handle.flush()
        os.fsync(handle.fileno())


def _load_private_key(path: Path) -> Any:
    raw = _secure_bytes(
        path,
        label="release approval private key",
        private=True,
    )
    try:
        key = ECC.import_key(raw)
    except (ValueError, TypeError, IndexError) as error:
        raise ValueError("release approval private key is invalid") from error
    if not key.has_private() or key.curve != "Ed25519":
        raise ValueError("release approval private key must be Ed25519")
    return key


def main() -> None:
    parser = argparse.ArgumentParser(prog="os-agent-release-sign")
    subparsers = parser.add_subparsers(dest="command", required=True)
    trust_parser = subparsers.add_parser(
        "build-trust",
        help="Derive a public trust record from an existing offline private key",
    )
    trust_parser.add_argument("--private-key", required=True, type=Path)
    trust_parser.add_argument("--key-id", required=True)
    trust_parser.add_argument("--approver-id", required=True)
    trust_parser.add_argument("--output", required=True, type=Path)
    sign_parser = subparsers.add_parser(
        "sign",
        help="Sign one reviewed authorization without printing key material",
    )
    sign_parser.add_argument("--private-key", required=True, type=Path)
    sign_parser.add_argument("--trust", required=True, type=Path)
    sign_parser.add_argument("--input", required=True, type=Path)
    sign_parser.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args()
    try:
        private_key = _load_private_key(arguments.private_key)
        if arguments.command == "build-trust":
            if not KEY_ID_PATTERN.fullmatch(arguments.key_id):
                raise ValueError("release approval key identifier is invalid")
            approver_id = arguments.approver_id.strip()
            if not approver_id:
                raise ValueError("release approver identifier is invalid")
            payload = {
                "schema_version": 1,
                "source": "os-agent-release-approval-trust",
                "algorithm": "ed25519",
                "key_id": arguments.key_id,
                "approver_id": approver_id,
                "public_key_pem": private_key.public_key().export_key(
                    format="PEM"
                ),
            }
            _write_exclusive_json(arguments.output, payload)
            key_id = arguments.key_id
        else:
            trust = load_release_approval_trust(arguments.trust)
            if (
                private_key.public_key().export_key(format="PEM")
                != trust.public_key.export_key(format="PEM")
            ):
                raise ValueError("private key does not match release trust")
            raw = _secure_bytes(
                arguments.input,
                label="unsigned release authorization",
                private=False,
            )
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("unsigned release authorization is invalid")
            authorization = payload.get("authorization")
            if (
                not isinstance(authorization, dict)
                or authorization.get("approved_by") != trust.approver_id
            ):
                raise ValueError("release approver does not match trust")
            sign_release_authorization_payload(
                payload,
                private_key=private_key,
                key_id=trust.key_id,
            )
            _write_exclusive_json(arguments.output, payload)
            key_id = trust.key_id
    except (
        FileExistsError,
        FileNotFoundError,
        json.JSONDecodeError,
        OSError,
        ValueError,
    ) as error:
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
                "status": "created",
                "key_id": key_id,
                "output": str(arguments.output.resolve()),
                "private_key_disclosed": False,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
