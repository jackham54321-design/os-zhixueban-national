from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import stat
import urllib.error
import urllib.request
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION
from os_agent_system.modules.content.validator import sha256_asset_tree
from os_agent_system.modules.release.assessment import (
    PRODUCTION_APPLICATION_PATH,
    PRODUCTION_INSTANCE_ID,
    PRODUCTION_ORIGIN,
)

RUNTIME_ATTESTATION_URL = (
    "http://127.0.0.1:8010/internal/deployment-attestation"
)
IDENTITY_ATTESTATION_URL = (
    "http://127.0.0.1:8011/internal/deployment-attestation"
)

COURSE_CURRENT_RECOVERY_KEYS = frozenset({
    "database_dump", "backend_wheel", "source_archive", "previous_workbook",
    "previous_assets", "qa_ledger", "non_secret_env",
})


def _recovery_path(path: Path) -> None:
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("recovery inputs require explicit absolute paths")
    for part in (*reversed(path.parents), path):
        if part.is_symlink():
            raise ValueError("recovery inputs cannot traverse symbolic links")


def _stable_metadata(metadata: os.stat_result) -> tuple[int, ...]:
    return (metadata.st_dev, metadata.st_ino, metadata.st_mode, metadata.st_size,
            metadata.st_mtime_ns, metadata.st_ctime_ns)


def recovery_component(path: Path, *, allow_empty: bool = False) -> dict[str, Any]:
    """Hash explicit recovery material, never serialize its contents."""
    _recovery_path(path)
    root_metadata = path.lstat()
    if root_metadata.st_mode & 0o002:
        raise ValueError("recovery material is world-writable")
    is_directory = path.is_dir()
    paths = sorted(path.rglob("*")) if is_directory else [path]
    initial_metadata = {item: item.lstat() for item in paths}
    files = []
    for item in paths:
        _recovery_path(item)
        metadata = initial_metadata[item]
        if metadata.st_mode & 0o002:
            raise ValueError("recovery material is world-writable")
        if stat.S_ISDIR(metadata.st_mode):
            continue
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("recovery material must contain only regular files")
        descriptor = os.open(item, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as handle:
            opened = os.fstat(handle.fileno())
            if _stable_metadata(opened) != _stable_metadata(metadata):
                raise ValueError("recovery material changed during open")
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
            after = os.fstat(handle.fileno())
            if (_stable_metadata(after) != _stable_metadata(opened)
                    or _stable_metadata(item.lstat()) != _stable_metadata(opened)):
                raise ValueError("recovery material changed during read")
            if not is_directory and opened.st_size == 0 and not allow_empty:
                raise ValueError("recovery material is empty")
        relative = item.relative_to(path).as_posix() if is_directory else item.name
        files.append((relative, digest, opened.st_size))
    if (_stable_metadata(path.lstat()) != _stable_metadata(root_metadata)
            or (is_directory and sorted(path.rglob("*")) != paths)
            or any(_stable_metadata(item.lstat()) != _stable_metadata(initial_metadata[item])
                   for item in paths)):
        raise ValueError("recovery material changed during enumeration")
    if not files:
        raise ValueError("recovery material is empty")
    if not is_directory:
        return {"sha256": files[0][1], "file_count": 1, "size_bytes": files[0][2]}
    aggregate = hashlib.sha256()
    for relative, digest, size in files:
        aggregate.update(f"{relative}\0{digest}\0{size}\n".encode())
    return {"sha256": aggregate.hexdigest(), "file_count": len(files),
            "size_bytes": sum(item[2] for item in files)}


def _course_recovery_inputs(path: Path | None) -> dict[str, Path] | None:
    if path is None:
        return None
    _recovery_path(path)
    payload = json.loads(_owner_only_bytes(path, label="recovery input paths"))
    if not isinstance(payload, dict) or set(payload) != COURSE_CURRENT_RECOVERY_KEYS:
        raise ValueError("recovery input paths have unsupported fields")
    if any(not isinstance(value, str) for value in payload.values()):
        raise ValueError("recovery input paths must be strings")
    return {name: Path(value) for name, value in payload.items()}


def _file_digest(path: Path) -> str:
    return str(recovery_component(path, allow_empty=True)["sha256"])


def _component_digest(paths: list[Path], *, root: Path) -> dict[str, Any]:
    return _logical_component_digest(
        [(path.relative_to(root).as_posix(), path) for path in paths]
    )


def _logical_component_digest(
    logical_paths: list[tuple[str, Path]],
) -> dict[str, Any]:
    files: list[tuple[str, str, int]] = []
    for logical_path, path in logical_paths:
        component = recovery_component(path, allow_empty=True)
        files.append(
            (
                logical_path,
                component["sha256"],
                component["size_bytes"],
            )
        )
    digest = hashlib.sha256()
    total_bytes = 0
    for relative, file_sha256, size_bytes in sorted(files):
        digest.update(
            f"{relative}\0{file_sha256}\0{size_bytes}\n".encode()
        )
        total_bytes += size_bytes
    return {
        "sha256": digest.hexdigest(),
        "file_count": len(files),
        "size_bytes": total_bytes,
    }


def _files_under(root: Path, *relative_roots: str) -> list[Path]:
    paths: list[Path] = []
    for relative_root in relative_roots:
        base = root / relative_root
        if base.is_file():
            paths.append(base)
            continue
        if not base.is_dir():
            raise ValueError(f"deployment component is missing: {relative_root}")
        paths.extend(
            path
            for path in base.rglob("*")
            if path.is_file()
            and not path.is_symlink()
            and "__pycache__" not in path.parts
        )
    if not paths:
        raise ValueError("deployment component is empty")
    return paths


def _single_file_component(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ValueError("deployment component is not a regular file")
    return recovery_component(path, allow_empty=True)


def _content_asset_root_paths(
    content_assets: Path,
    content_asset_roots: Sequence[Path],
) -> tuple[Path, ...]:
    roots: list[Path] = []
    for configured in (content_assets, *content_asset_roots):
        resolved = configured.resolve(strict=True)
        if not resolved.is_dir():
            raise ValueError("content asset root is not a directory")
        if resolved not in roots:
            roots.append(resolved)
    if not roots or len(roots) > 16:
        raise ValueError("content asset roots must contain 1 to 16 directories")
    return tuple(roots)


def _content_asset_root_entries(
    roots: Sequence[Path],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen_tree_digests: set[str] = set()
    for root in roots:
        asset_files = [
            path for path in _files_under(root, ".") if path.name != ".DS_Store"
        ]
        if not asset_files:
            raise ValueError("content asset root is empty")
        component = _component_digest(asset_files, root=root)
        tree_sha256, tree_file_count = sha256_asset_tree(root)
        if tree_sha256 in seen_tree_digests:
            raise ValueError("content asset roots contain duplicate asset trees")
        seen_tree_digests.add(tree_sha256)
        if tree_file_count != component["file_count"]:
            raise ValueError("content asset root file accounting is inconsistent")
        entries.append(
            {
                "assets_sha256": tree_sha256,
                "component_sha256": component["sha256"],
                "file_count": component["file_count"],
                "size_bytes": component["size_bytes"],
            }
        )
    return sorted(
        entries,
        key=lambda entry: (
            entry["assets_sha256"],
            entry["component_sha256"],
        ),
    )


def build_deployment_manifest(
    project_root: Path,
    *,
    consent_document: Path,
    content_workbook: Path,
    content_assets: Path,
    content_asset_roots: Sequence[Path] = (),
    teacher_approval: Path | None = None,
    teacher_review_pending: bool = False,
    course_current_recovery: dict[str, Path] | None = None,
) -> dict[str, Any]:
    recovery = {}
    snapshots: dict[Path, dict[str, Any]] = {}
    if course_current_recovery is not None:
        if set(course_current_recovery) != COURSE_CURRENT_RECOVERY_KEYS:
            raise ValueError("course-current recovery inputs are incomplete or unsupported")
        for name, path in course_current_recovery.items():
            _recovery_path(path)
            if path.is_dir() != (name == "previous_assets"):
                raise ValueError("recovery input file/directory type is invalid")
            snapshots[path] = recovery_component(path)
            recovery["recovery_" + name] = snapshots[path]
        # Check the original paths before resolve() could hide a symlink.
        for path in (project_root, consent_document, content_workbook, content_assets,
                     *content_asset_roots):
            _recovery_path(path)
        for relative in (
            "backend/src", "backend/migrations", "web/dist", "infra/nginx",
            "infra/systemd", "infra/postgres", "infra/maintenance",
            "backend/alembic.ini", "backend/pyproject.toml", "backend/uv.lock",
            "web/package.json", "web/pnpm-lock.yaml",
        ):
            snapshots[project_root / relative] = recovery_component(project_root / relative)
        for path in (content_workbook, consent_document, content_assets, *content_asset_roots):
            snapshots[path] = recovery_component(path)
        if teacher_approval is not None:
            snapshots[teacher_approval] = recovery_component(teacher_approval)
        for relative in (
            "infra/systemd/os-agent-api.service", "infra/systemd/os-agent-identity.service",
            "infra/nginx/os-agent-production-server.conf.template",
            "infra/nginx/os-agent-maintenance.conf.template",
        ):
            if not (project_root / relative).is_file():
                raise ValueError("required course-current deployment file is missing")
        recovery["maintenance_page"] = recovery_component(project_root / "infra/maintenance")
    root = project_root.resolve(strict=True)
    consent = consent_document.resolve(strict=True)
    workbook = content_workbook.resolve(strict=True)
    assets = content_assets.resolve(strict=True)
    if teacher_review_pending and teacher_approval is not None:
        raise ValueError("pending teacher review cannot include a teacher approval file")
    if not teacher_review_pending and teacher_approval is None:
        raise ValueError("provide teacher approval or explicitly select pending teacher review")
    approval = teacher_approval.resolve(strict=True) if teacher_approval is not None else None
    asset_roots = _content_asset_root_paths(assets, content_asset_roots)
    asset_root_entries = _content_asset_root_entries(asset_roots)
    components = {
        "backend_package": _package_component(
            root / "backend/src/os_agent_system"
        ),
        "backend_runtime": _component_digest(
            _files_under(
                root,
                "backend/src",
                "backend/migrations",
                "backend/alembic.ini",
                "backend/pyproject.toml",
                "backend/uv.lock",
            ),
            root=root,
        ),
        "frontend_dist": _component_digest(
            _files_under(root, "web/dist"),
            root=root,
        ),
        "frontend_lock": _component_digest(
            _files_under(
                root,
                "web/package.json",
                "web/pnpm-lock.yaml",
            ),
            root=root,
        ),
        "reverse_proxy": _component_digest(
            _files_under(root, "infra/nginx"),
            root=root,
        ),
        "service_units": _component_digest(
            _files_under(root, "infra/systemd"),
            root=root,
        ),
        "database_privileges": _component_digest(
            _files_under(root, "infra/postgres"),
            root=root,
        ),
        "consent_document": _single_file_component(consent),
        "content_workbook": _single_file_component(workbook),
        "content_assets": _component_digest(
            _files_under(assets, "."),
            root=assets,
        ),
    }
    if approval is not None:
        components["teacher_approval"] = _single_file_component(approval)
    components.update(recovery)
    result = {
        "schema_version": 1,
        **({"recovery_contract": "course-current-recovery-v1"} if recovery else {}),
        "artifact_id": str(uuid4()),
        "generated_at": datetime.now(UTC).isoformat(),
        "deployment_target": {
            "instance_id": PRODUCTION_INSTANCE_ID,
            "public_origin": PRODUCTION_ORIGIN,
            "application_path": PRODUCTION_APPLICATION_PATH,
        },
        "alembic_revision": EXPECTED_ALEMBIC_REVISION,
        "content_binding": {
            "workbook_sha256": _file_digest(workbook),
            "assets_sha256": sha256_asset_tree(assets)[0],
            "teacher_approval_sha256": _file_digest(approval) if approval is not None else None,
            "teacher_review_status": "pending" if teacher_review_pending else "approved",
        },
        "content_asset_roots": asset_root_entries,
        "components": components,
    }
    if any(recovery_component(path) != snapshot for path, snapshot in snapshots.items()):
        raise ValueError("deployment material changed while building manifest")
    return result


def _owner_only_bytes(
    path: Path,
    *,
    label: str,
    max_bytes: int = 5 * 1024 * 1024,
) -> bytes:
    try:
        metadata = path.lstat()
    except OSError as error:
        raise ValueError(f"{label} is unreadable") from error
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_mode & 0o077
        or not 1 <= metadata.st_size <= max_bytes
    ):
        raise ValueError(f"{label} must be an owner-only regular file")
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as handle:
            opened = os.fstat(handle.fileno())
            if _stable_metadata(opened) != _stable_metadata(metadata):
                raise ValueError(f"{label} changed during open")
            payload = handle.read(max_bytes + 1)
            if (_stable_metadata(os.fstat(handle.fileno())) != _stable_metadata(opened)
                    or _stable_metadata(path.lstat()) != _stable_metadata(opened)):
                raise ValueError(f"{label} changed during read")
    except OSError as error:
        raise ValueError(f"{label} is unreadable") from error
    if len(payload) > max_bytes:
        raise ValueError(f"{label} is too large")
    return payload


def _nginx_blocks(rendered: str, keyword: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    pattern = re.compile(rf"\b{re.escape(keyword)}(?:\s+([^{{;]+))?\s*\{{")
    for match in pattern.finditer(rendered):
        depth = 1
        cursor = match.end()
        while cursor < len(rendered) and depth:
            if rendered[cursor] == "{":
                depth += 1
            elif rendered[cursor] == "}":
                depth -= 1
            cursor += 1
        if depth == 0:
            blocks.append(((match.group(1) or "").strip(), rendered[match.end() : cursor - 1]))
    return blocks


def _nginx_top_level_directives(block: str) -> list[str]:
    directives: list[str] = []
    depth = 0
    start = 0
    for index, character in enumerate(block):
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                start = index + 1
        elif character == ";" and depth == 0:
            directive = " ".join(block[start:index].split())
            if directive:
                directives.append(directive)
            start = index + 1
    return directives


def _nginx_server_names(directives: list[str]) -> list[str]:
    names: list[str] = []
    for directive in directives:
        tokens = directive.split()
        if tokens and tokens[0] == "server_name":
            names.extend(tokens[1:])
    return names


def _nginx_has_listen(
    directives: list[str],
    *,
    port: str,
    require_ssl: bool,
) -> bool:
    for directive in directives:
        tokens = directive.split()
        if not tokens or tokens[0] != "listen":
            continue
        endpoint = tokens[1] if len(tokens) > 1 else ""
        endpoint_port = endpoint.rsplit(":", maxsplit=1)[-1].rstrip("]")
        if endpoint_port != port:
            continue
        if ("ssl" in tokens) == require_ssl:
            return True
    return False


def _strip_nginx_comments(rendered: str) -> str:
    """Keep literal # characters in quoted values, including static HTML/CSS."""
    output: list[str] = []
    quote: str | None = None
    escaped = False
    comment = False
    for character in rendered:
        if comment:
            if character == "\n":
                comment = False
                output.append(character)
            continue
        if escaped:
            output.append(character)
            escaped = False
            continue
        if character == "\\":
            output.append(character)
            escaped = True
            continue
        if quote is not None:
            output.append(character)
            if character == quote:
                quote = None
        elif character in ("'", '"'):
            quote = character
            output.append(character)
        elif character == "#":
            comment = True
        else:
            output.append(character)
    return "".join(output)


def _verify_effective_nginx(
    path: Path,
    *,
    expected_web_dist: Path,
) -> dict[str, Any]:
    raw = _owner_only_bytes(path, label="effective Nginx configuration")
    try:
        rendered = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("effective Nginx configuration is not UTF-8") from error
    active = _strip_nginx_comments(rendered)
    expected_root = str(expected_web_dist.resolve(strict=True))
    https_candidates: list[dict[str, bool]] = []
    redirect_candidates: list[bool] = []
    for _, server_block in _nginx_blocks(active, "server"):
        directives = _nginx_top_level_directives(server_block)
        if _nginx_server_names(directives) != ["os.uplinkwolf.cn"]:
            continue
        if _nginx_has_listen(directives, port="443", require_ssl=True):
            api_blocks = [
                block
                for argument, block in _nginx_blocks(server_block, "location")
                if argument == "/api/"
            ]
            identity_auth_blocks = [
                block
                for argument, block in _nginx_blocks(server_block, "location")
                if argument == "^~ /api/v1/auth/"
            ]
            identity_admin_blocks = [
                block
                for argument, block in _nginx_blocks(server_block, "location")
                if argument == "^~ /api/v1/admin/roles/"
            ]
            root_blocks = [
                block
                for argument, block in _nginx_blocks(server_block, "location")
                if argument == "/"
            ]
            https_candidates.append(
                {
                    "https_tls_listener": True,
                    "https_certificates": any(
                        directive.startswith("ssl_certificate ")
                        for directive in directives
                    )
                    and any(
                        directive.startswith("ssl_certificate_key ")
                        for directive in directives
                    ),
                    "static_root_matches_dist": (
                        f"root {expected_root}" in directives
                    ),
                    "spa_fallback": any(
                        "try_files $uri $uri/ /index.html"
                        in _nginx_top_level_directives(block)
                        for block in root_blocks
                    ),
                    "api_proxy_same_server": any(
                        "proxy_pass http://127.0.0.1:8010/api/"
                        in _nginx_top_level_directives(block)
                        for block in api_blocks
                    ),
                    "identity_auth_proxy_isolated": any(
                        "proxy_pass http://127.0.0.1:8011"
                        in _nginx_top_level_directives(block)
                        for block in identity_auth_blocks
                    ),
                    "identity_admin_proxy_isolated": any(
                        "proxy_pass http://127.0.0.1:8011"
                        in _nginx_top_level_directives(block)
                        for block in identity_admin_blocks
                    ),
                }
            )
        if _nginx_has_listen(directives, port="80", require_ssl=False):
            # 该 HTTP server 的 `return 308` 可能放在 `location / {}` 内
            # (为保证 `/.well-known/acme-challenge/` 免于跳转的加固结构),
            # 与 server 顶层写法功能等价; 两者都算数。
            redirect_candidates.append(
                "return 308 https://$host$request_uri" in directives
                or "return 308 https://$host$request_uri" in server_block
            )
    complete_https = next(
        (
            candidate
            for candidate in https_candidates
            if all(candidate.values())
        ),
        None,
    )
    checks = {
        "dedicated_https_server": complete_https is not None,
        "https_tls_listener": bool(
            complete_https and complete_https["https_tls_listener"]
        ),
        "https_certificates": bool(
            complete_https and complete_https["https_certificates"]
        ),
        "static_root_matches_dist": bool(
            complete_https and complete_https["static_root_matches_dist"]
        ),
        "spa_fallback": bool(
            complete_https and complete_https["spa_fallback"]
        ),
        "api_proxy_same_server": bool(
            complete_https and complete_https["api_proxy_same_server"]
        ),
        "identity_auth_proxy_isolated": bool(
            complete_https
            and complete_https["identity_auth_proxy_isolated"]
        ),
        "identity_admin_proxy_isolated": bool(
            complete_https
            and complete_https["identity_admin_proxy_isolated"]
        ),
        "dedicated_http_redirect": any(redirect_candidates),
    }
    return {
        "status": "verified" if all(checks.values()) else "blocked",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "checks": checks,
    }


def _parse_environment_file(
    path: Path,
    *,
    content_workbook: Path,
    content_assets: Path,
    content_asset_roots: Sequence[Path] = (),
    consent_document: Path,
) -> dict[str, Any]:
    raw = _owner_only_bytes(
        path,
        label="production environment configuration",
        max_bytes=128 * 1024,
    )
    try:
        rendered = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(
            "production environment configuration is not UTF-8"
        ) from error
    values: dict[str, str] = {}
    for line in rendered.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            raise ValueError("production environment entry is malformed")
        key, value = stripped.split("=", maxsplit=1)
        # systemd EnvironmentFile 语义: 整个值被单/双引号包裹时剥掉引号。
        # 生产 os-agent.env 为保证 bash `source` 安全会用单引号包裹 JSON 值，
        # 运行时经 systemd 剥引号后才是真实配置值——解析必须对齐。
        if (
            len(value) >= 2
            and value[0] in "\"'"
            and value[-1] == value[0]
        ):
            value = value[1:-1]
        if key in values:
            raise ValueError("production environment contains duplicate keys")
        values[key] = value
    forbidden = {
        "OS_AGENT_MODEL_API_KEY",
        "OS_AGENT_AUTH_TOKEN_PEPPER",
        "OS_AGENT_DATABASE_PASSWORD",
        "OS_AGENT_IDENTITY_DATABASE_PASSWORD",
    }
    required = {
        "OS_AGENT_ENVIRONMENT",
        "OS_AGENT_DATABASE_URL",
        "OS_AGENT_IDENTITY_DATABASE_URL",
        "OS_AGENT_CORS_ORIGINS",
        "OS_AGENT_CONTENT_WORKBOOK",
        "OS_AGENT_CONTENT_ASSETS",
        "OS_AGENT_EXAM_408_STAGE_SOURCE_IDS",
        "OS_AGENT_PILOT_CONSENT_DOCUMENT_FILE",
        "OS_AGENT_PILOT_CONSENT_POLICY_SHA256",
        "OS_AGENT_MODEL_PROVIDER",
        "OS_AGENT_MODEL_API_BASE",
        "OS_AGENT_MODEL_BASE_MODEL",
        "OS_AGENT_MODEL_FAST_MODEL",
        "OS_AGENT_MODEL_STRONG_MODEL",
    }
    expected_asset_roots = _content_asset_root_paths(
        content_assets,
        content_asset_roots,
    )
    configured_asset_roots: list[Path] = []
    asset_roots_shape = True
    primary_assets = values.get("OS_AGENT_CONTENT_ASSETS", "")
    try:
        primary_path = Path(primary_assets)
        if not primary_path.is_absolute():
            raise ValueError("primary content asset root must be absolute")
        primary_resolved = primary_path.resolve(strict=True)
        if not primary_resolved.is_dir():
            raise ValueError("primary content asset root must be a directory")
        configured_asset_roots.append(primary_resolved)
        additional_raw = values.get("OS_AGENT_CONTENT_ASSET_ROOTS")
        if additional_raw is not None:
            additional = json.loads(additional_raw)
            if not isinstance(additional, list) or len(additional) > 16:
                raise ValueError("additional content asset roots must be a list")
            for item in additional:
                if not isinstance(item, str):
                    raise ValueError("content asset root must be a string")
                candidate = Path(item)
                if not candidate.is_absolute():
                    raise ValueError("content asset root must be absolute")
                resolved = candidate.resolve(strict=True)
                if not resolved.is_dir():
                    raise ValueError("content asset root must be a directory")
                if resolved in configured_asset_roots:
                    raise ValueError("content asset roots must be unique")
                configured_asset_roots.append(resolved)
    except (OSError, ValueError, json.JSONDecodeError):
        asset_roots_shape = False
    checks = {
        "required_keys": required.issubset(values),
        "no_inline_secrets": forbidden.isdisjoint(values),
        "production_mode": values.get("OS_AGENT_ENVIRONMENT") == "production",
        "runtime_database": values.get("OS_AGENT_DATABASE_URL")
        == (
            "postgresql+psycopg://"
            "os_agent_runtime@127.0.0.1:5432/os_agent"
        ),
        "identity_database": values.get("OS_AGENT_IDENTITY_DATABASE_URL")
        == (
            "postgresql+psycopg://"
            "os_agent_identity@127.0.0.1:5432/os_agent"
        ),
        "cors_origin": values.get("OS_AGENT_CORS_ORIGINS")
        == '["https://os.uplinkwolf.cn"]',
        "workbook_path": values.get("OS_AGENT_CONTENT_WORKBOOK")
        == str(content_workbook.resolve(strict=True)),
        "assets_path": (
            asset_roots_shape
            and content_assets.resolve(strict=True) in configured_asset_roots
        ),
        "asset_roots_shape": asset_roots_shape,
        "asset_roots_exact": (
            asset_roots_shape
            and len(configured_asset_roots) == len(expected_asset_roots)
            and set(configured_asset_roots) == set(expected_asset_roots)
        ),
        "exam_408_scope_derived": values.get(
            "OS_AGENT_EXAM_408_STAGE_SOURCE_IDS"
        ) == "[]",
        "consent_path": values.get("OS_AGENT_PILOT_CONSENT_DOCUMENT_FILE")
        == str(consent_document.resolve(strict=True)),
        "consent_digest_shape": bool(
            re.fullmatch(
                r"[0-9a-f]{64}",
                values.get("OS_AGENT_PILOT_CONSENT_POLICY_SHA256", ""),
            )
        ),
        "model_provider": values.get("OS_AGENT_MODEL_PROVIDER") == "qwen",
        "model_api_base": values.get("OS_AGENT_MODEL_API_BASE")
        == "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "base_model": values.get("OS_AGENT_MODEL_BASE_MODEL")
        == "qwen3.8-flash",
        "fast_model": values.get("OS_AGENT_MODEL_FAST_MODEL")
        == "qwen3.8-flash",
        "strong_model": values.get("OS_AGENT_MODEL_STRONG_MODEL")
        == "qwen3.8-flash",
    }
    return {
        "status": "verified" if all(checks.values()) else "blocked",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "checks": checks,
        "keys": sorted(values),
        "configured_asset_roots": [
            str(root) for root in configured_asset_roots
        ],
    }


def _installed_systemd_component(
    project_root: Path,
    installed_directory: Path,
) -> dict[str, Any]:
    source_root = project_root / "infra/systemd"
    sources = _files_under(project_root, "infra/systemd")
    logical_paths = [
        (
            source.relative_to(project_root).as_posix(),
            installed_directory
            / source.relative_to(source_root),
        )
        for source in sources
    ]
    return _logical_component_digest(logical_paths)


def _package_component(package_root: Path) -> dict[str, Any]:
    files = _files_under(package_root, ".")
    return _logical_component_digest(
        [
            (path.relative_to(package_root).as_posix(), path)
            for path in files
        ]
    )


_PROCESS_STARTED_AT = datetime.now(UTC).isoformat()


def runtime_package_identity() -> dict[str, Any]:
    package_root = Path(__file__).resolve().parents[2]
    import_origin = (package_root / "__init__.py").resolve(strict=True)
    component = _package_component(package_root)
    return {
        "schema_version": "os-agent-runtime-package-identity-v1",
        "process_id": os.getpid(),
        "process_started_at": _PROCESS_STARTED_AT,
        "package_root": str(package_root),
        "import_origin": str(import_origin),
        "package_sha256": component["sha256"],
        "package_file_count": component["file_count"],
    }


def _fetch_process_attestation(
    url: str,
    *,
    process_name: str,
) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=5) as response:
            if response.status != 200:
                raise ValueError(f"live {process_name} attestation was rejected")
            raw = response.read(128 * 1024 + 1)
    except (OSError, urllib.error.URLError, http.client.HTTPException) as error:
        raise ValueError(
            f"live {process_name} attestation is unavailable"
        ) from error
    if len(raw) > 128 * 1024:
        raise ValueError(f"live {process_name} attestation is too large")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"live {process_name} attestation is invalid") from error
    if not isinstance(payload, dict):
        raise ValueError(f"live {process_name} attestation is invalid")
    return payload


def _fetch_runtime_attestation() -> dict[str, Any]:
    return _fetch_process_attestation(
        RUNTIME_ATTESTATION_URL,
        process_name="runtime",
    )


def _fetch_identity_attestation() -> dict[str, Any]:
    return _fetch_process_attestation(
        IDENTITY_ATTESTATION_URL,
        process_name="identity",
    )


def _runtime_package_receipt(
    project_root: Path,
    attestation: dict[str, Any],
    *,
    expected_schema_version: str = "os-agent-runtime-attestation-v1",
) -> dict[str, Any]:
    source_root = (project_root / "backend/src/os_agent_system").resolve(
        strict=True
    )
    expected = _package_component(source_root)
    package_root_value = attestation.get("package_root")
    import_origin_value = attestation.get("import_origin")
    runtime_root = Path(package_root_value) if isinstance(package_root_value, str) else None
    import_origin = (
        Path(import_origin_value) if isinstance(import_origin_value, str) else None
    )
    application_venv = (project_root / "backend/.venv").resolve(strict=True)
    try:
        resolved_runtime_root = (
            runtime_root.resolve(strict=True) if runtime_root is not None else None
        )
        if resolved_runtime_root is None:
            raise ValueError
        relative_runtime_root = resolved_runtime_root.relative_to(
            application_venv
        )
        within_application_venv = (
            runtime_root is not None
            and not runtime_root.is_symlink()
            and len(relative_runtime_root.parts) == 4
            and relative_runtime_root.parts[0] == "lib"
            and relative_runtime_root.parts[1].startswith("python")
            and relative_runtime_root.parts[2] == "site-packages"
            and relative_runtime_root.parts[3] == "os_agent_system"
        )
    except (OSError, ValueError):
        resolved_runtime_root = None
        within_application_venv = False
    try:
        resolved_import_origin = (
            import_origin.resolve(strict=True) if import_origin is not None else None
        )
    except OSError:
        resolved_import_origin = None
    expected_origin = (
        (resolved_runtime_root / "__init__.py").resolve(strict=True)
        if resolved_runtime_root is not None
        else None
    )
    installed_sha256 = attestation.get("package_sha256")
    installed_file_count = attestation.get("package_file_count")
    startup_sha256 = attestation.get("startup_package_sha256")
    startup_file_count = attestation.get("startup_package_file_count")
    current_disk_sha256 = attestation.get("current_disk_package_sha256")
    current_disk_file_count = attestation.get(
        "current_disk_package_file_count"
    )
    process_id = attestation.get("process_id")
    checks = {
        "live_process_attestation": (
            attestation.get("schema_version") == expected_schema_version
            and isinstance(process_id, int)
            and process_id > 0
        ),
        "package_digest": installed_sha256 == expected["sha256"],
        "package_file_count": installed_file_count == expected["file_count"],
        "startup_package_digest": startup_sha256 == expected["sha256"],
        "startup_package_file_count": (
            startup_file_count == expected["file_count"]
        ),
        "current_disk_package_digest": (
            current_disk_sha256 == expected["sha256"]
        ),
        "current_disk_package_file_count": (
            current_disk_file_count == expected["file_count"]
        ),
        "within_application_venv": within_application_venv,
        "import_origin": resolved_import_origin == expected_origin,
        "startup_import_origin": (
            attestation.get("startup_import_origin")
            == str(expected_origin or "")
        ),
    }
    return {
        "status": "verified" if all(checks.values()) else "blocked",
        "source_sha256": expected["sha256"],
        "installed_sha256": installed_sha256,
        "source_file_count": expected["file_count"],
        "installed_file_count": installed_file_count,
        "startup_installed_sha256": startup_sha256,
        "startup_installed_file_count": startup_file_count,
        "current_disk_installed_sha256": current_disk_sha256,
        "current_disk_installed_file_count": current_disk_file_count,
        "import_origin": str(resolved_import_origin or ""),
        "process_id": process_id,
        "process_started_at": attestation.get("process_started_at"),
        "startup_process_started_at": attestation.get(
            "startup_process_started_at"
        ),
        "checks": checks,
    }


def build_target_deployment_receipt(
    manifest_path: Path,
    *,
    project_root: Path,
    consent_document: Path,
    content_workbook: Path,
    content_assets: Path,
    content_asset_roots: Sequence[Path] = (),
    teacher_approval: Path | None = None,
    teacher_review_pending: bool = False,
    installed_systemd_directory: Path,
    effective_nginx_config: Path,
    environment_file: Path,
    course_current_recovery: dict[str, Path] | None = None,
) -> dict[str, Any]:
    manifest_raw = _owner_only_bytes(
        manifest_path,
        label="source deployment manifest",
    )
    try:
        manifest = json.loads(manifest_raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("source deployment manifest is invalid") from error
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("alembic_revision") != EXPECTED_ALEMBIC_REVISION
        or manifest.get("deployment_target")
        != {
            "instance_id": PRODUCTION_INSTANCE_ID,
            "public_origin": PRODUCTION_ORIGIN,
            "application_path": PRODUCTION_APPLICATION_PATH,
        }
    ):
        raise ValueError("source deployment manifest binding is invalid")
    deployed = build_deployment_manifest(
        project_root,
        consent_document=consent_document,
        content_workbook=content_workbook,
        content_assets=content_assets,
        content_asset_roots=content_asset_roots,
        teacher_approval=teacher_approval,
        teacher_review_pending=teacher_review_pending,
        course_current_recovery=course_current_recovery,
    )
    if manifest.get("recovery_contract") != deployed.get("recovery_contract"):
        raise ValueError("target recovery contract does not match source manifest")
    expected_components = manifest.get("components")
    if not isinstance(expected_components, dict):
        raise ValueError("source deployment components are invalid")
    component_matches = {
        name: deployed["components"].get(name) == expected_components.get(name)
        for name in expected_components
    }
    source_asset_roots = manifest.get("content_asset_roots")
    if not isinstance(source_asset_roots, list):
        raise ValueError("source content asset roots are invalid")
    asset_root_matches = (
        deployed["content_asset_roots"] == source_asset_roots
    )
    installed_systemd = _installed_systemd_component(
        project_root.resolve(strict=True),
        installed_systemd_directory.resolve(strict=True),
    )
    service_units_match = (
        installed_systemd == expected_components.get("service_units")
    )
    nginx = _verify_effective_nginx(
        effective_nginx_config,
        expected_web_dist=project_root.resolve(strict=True) / "web/dist",
    )
    environment = _parse_environment_file(
        environment_file,
        content_workbook=content_workbook,
        content_assets=content_assets,
        content_asset_roots=content_asset_roots,
        consent_document=consent_document,
    )
    runtime_attestation = _fetch_runtime_attestation()
    runtime_package = _runtime_package_receipt(
        project_root.resolve(strict=True),
        runtime_attestation,
    )
    identity_attestation = _fetch_identity_attestation()
    identity_package = _runtime_package_receipt(
        project_root.resolve(strict=True),
        identity_attestation,
        expected_schema_version="os-agent-identity-attestation-v1",
    )
    raw_database_asset_digests = runtime_attestation.get(
        "database_content_asset_sha256s"
    )
    database_asset_digest_values = (
        raw_database_asset_digests
        if isinstance(raw_database_asset_digests, list)
        else []
    )
    database_asset_digests_valid = (
        isinstance(raw_database_asset_digests, list)
        and len(raw_database_asset_digests) <= 16
        and all(
            isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{64}", value) is not None
            for value in raw_database_asset_digests
        )
        and len(set(raw_database_asset_digests))
        == len(raw_database_asset_digests)
    )
    database_asset_digests = sorted(
        database_asset_digest_values if database_asset_digests_valid else []
    )
    required_asset_digests = sorted(
        {
            *database_asset_digests,
            str(deployed["content_binding"]["assets_sha256"]),
        }
    )
    deployed_asset_digests = sorted(
        str(entry["assets_sha256"])
        for entry in deployed["content_asset_roots"]
    )
    required_asset_roots_match = (
        database_asset_digests_valid
        and deployed_asset_digests == required_asset_digests
    )
    raw_runtime_asset_roots = runtime_attestation.get(
        "runtime_content_asset_roots"
    )
    runtime_asset_root_values = (
        raw_runtime_asset_roots
        if isinstance(raw_runtime_asset_roots, list)
        else []
    )
    runtime_asset_roots_valid = (
        isinstance(raw_runtime_asset_roots, list)
        and 1 <= len(raw_runtime_asset_roots) <= 16
        and all(
            isinstance(entry, dict)
            and isinstance(entry.get("path"), str)
            and Path(entry["path"]).is_absolute()
            and isinstance(entry.get("assets_sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", entry["assets_sha256"])
            is not None
            and isinstance(entry.get("file_count"), int)
            and entry["file_count"] > 0
            for entry in raw_runtime_asset_roots
        )
        and len(
            {
                entry["path"]
                for entry in raw_runtime_asset_roots
                if isinstance(entry, dict) and "path" in entry
            }
        )
        == len(raw_runtime_asset_roots)
        and len(
            {
                entry["assets_sha256"]
                for entry in raw_runtime_asset_roots
                if isinstance(entry, dict) and "assets_sha256" in entry
            }
        )
        == len(raw_runtime_asset_roots)
    )
    runtime_asset_roots = sorted(
        runtime_asset_root_values if runtime_asset_roots_valid else [],
        key=lambda entry: (entry["assets_sha256"], entry["path"]),
    )
    deployed_file_counts = {
        str(entry["assets_sha256"]): int(entry["file_count"])
        for entry in deployed["content_asset_roots"]
    }
    runtime_asset_roots_match = (
        runtime_asset_roots_valid
        and sorted(entry["path"] for entry in runtime_asset_roots)
        == sorted(environment["configured_asset_roots"])
        and sorted(entry["assets_sha256"] for entry in runtime_asset_roots)
        == required_asset_digests
        and all(
            deployed_file_counts.get(entry["assets_sha256"])
            == entry["file_count"]
            for entry in runtime_asset_roots
        )
    )
    actual_alembic_revision = runtime_attestation.get("alembic_revision")
    database_revision_verified = (
        isinstance(actual_alembic_revision, str)
        and
        actual_alembic_revision == manifest["alembic_revision"]
        == EXPECTED_ALEMBIC_REVISION
    )
    database_revision = {
        "status": "verified" if database_revision_verified else "blocked",
        "expected": EXPECTED_ALEMBIC_REVISION,
        "actual": actual_alembic_revision,
    }
    passed = (
        bool(component_matches)
        and deployed["content_binding"] == manifest.get("content_binding")
        and set(deployed["components"]) == set(expected_components)
        and all(component_matches.values())
        and asset_root_matches
        and service_units_match
        and nginx["status"] == "verified"
        and environment["status"] == "verified"
        and runtime_package["status"] == "verified"
        and identity_package["status"] == "verified"
        and database_revision["status"] == "verified"
        and required_asset_roots_match
        and runtime_asset_roots_match
    )
    return {
        "schema_version": 2,
        "source": "os-agent-target-deployment-verification",
        "status": "passed" if passed else "blocked",
        "checked_at": datetime.now(UTC).isoformat(),
        "deployment_target": manifest["deployment_target"],
        "source_manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
        "alembic_revision": EXPECTED_ALEMBIC_REVISION,
        "content_binding": deployed["content_binding"],
        "content_asset_roots": deployed["content_asset_roots"],
        "asset_root_matches": asset_root_matches,
        "database_content_asset_sha256s": database_asset_digests,
        "required_content_asset_sha256s": required_asset_digests,
        "required_asset_roots_match": required_asset_roots_match,
        "runtime_content_asset_roots": runtime_asset_roots,
        "runtime_asset_roots_match": runtime_asset_roots_match,
        "component_matches": component_matches,
        "installed_service_units": {
            "status": "verified" if service_units_match else "blocked",
            "sha256": installed_systemd["sha256"],
            "file_count": installed_systemd["file_count"],
        },
        "effective_nginx": nginx,
        "environment_config": environment,
        "runtime_package": runtime_package,
        "identity_package": identity_package,
        "database_revision": database_revision,
        "release_gate_eligible": passed,
    }


def _write_exclusive(path: Path, payload: dict[str, Any]) -> None:
    if not path.parent.is_dir():
        raise FileNotFoundError("deployment manifest output directory is missing")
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


def main() -> None:
    parser = argparse.ArgumentParser(prog="os-agent-deployment-manifest")
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--consent-document", required=True, type=Path)
    parser.add_argument("--content-workbook", required=True, type=Path)
    parser.add_argument("--content-assets", required=True, type=Path)
    parser.add_argument(
        "--content-asset-root",
        action="append",
        default=[],
        type=Path,
    )
    teacher = parser.add_mutually_exclusive_group(required=True)
    teacher.add_argument("--teacher-approval", type=Path)
    teacher.add_argument("--teacher-review-pending", action="store_true")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--course-current-recovery-inputs", type=Path)
    arguments = parser.parse_args()
    manifest = build_deployment_manifest(
        arguments.project_root,
        consent_document=arguments.consent_document,
        content_workbook=arguments.content_workbook,
        content_assets=arguments.content_assets,
        content_asset_roots=arguments.content_asset_root,
        teacher_approval=arguments.teacher_approval,
        teacher_review_pending=arguments.teacher_review_pending,
        course_current_recovery=_course_recovery_inputs(arguments.course_current_recovery_inputs),
    )
    _write_exclusive(arguments.output, manifest)
    print(
        json.dumps(
            {
                "status": "created",
                "artifact_id": manifest["artifact_id"],
                "alembic_revision": manifest["alembic_revision"],
                "output": str(arguments.output.resolve()),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )


def target_main() -> None:
    parser = argparse.ArgumentParser(
        prog="os-agent-deployment-verify-target"
    )
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--consent-document", required=True, type=Path)
    parser.add_argument("--content-workbook", required=True, type=Path)
    parser.add_argument("--content-assets", required=True, type=Path)
    parser.add_argument(
        "--content-asset-root",
        action="append",
        default=[],
        type=Path,
    )
    teacher = parser.add_mutually_exclusive_group(required=True)
    teacher.add_argument("--teacher-approval", type=Path)
    teacher.add_argument("--teacher-review-pending", action="store_true")
    parser.add_argument(
        "--installed-systemd-directory",
        default=Path("/etc/systemd/system"),
        type=Path,
    )
    parser.add_argument("--effective-nginx-config", required=True, type=Path)
    parser.add_argument("--environment-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--course-current-recovery-inputs", type=Path)
    arguments = parser.parse_args()
    receipt = build_target_deployment_receipt(
        arguments.manifest,
        project_root=arguments.project_root,
        consent_document=arguments.consent_document,
        content_workbook=arguments.content_workbook,
        content_assets=arguments.content_assets,
        content_asset_roots=arguments.content_asset_root,
        teacher_approval=arguments.teacher_approval,
        teacher_review_pending=arguments.teacher_review_pending,
        installed_systemd_directory=arguments.installed_systemd_directory,
        effective_nginx_config=arguments.effective_nginx_config,
        environment_file=arguments.environment_file,
        course_current_recovery=_course_recovery_inputs(arguments.course_current_recovery_inputs),
    )
    _write_exclusive(arguments.output, receipt)
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "release_gate_eligible": receipt["release_gate_eligible"],
                "output": str(arguments.output.resolve()),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    if receipt["status"] != "passed":
        raise SystemExit(3)


if __name__ == "__main__":
    main()
