from __future__ import annotations

import http.client
import json
import os
import shutil
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION
from os_agent_system.modules.release import deployment_manifest
from os_agent_system.modules.release.deployment_manifest import (
    _parse_environment_file,
    _verify_effective_nginx,
    build_deployment_manifest,
    build_target_deployment_receipt,
)


def test_runtime_expected_revision_matches_the_only_alembic_head() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "migrations"))

    assert ScriptDirectory.from_config(config).get_heads() == [
        EXPECTED_ALEMBIC_REVISION
    ]


def test_legacy_root_deploy_script_is_unconditionally_retired() -> None:
    script = (
        Path(__file__).resolve().parents[2]
        / "infra/scripts/os-agent-deploy-release.sh"
    ).read_text(encoding="utf-8")

    assert "legacy deployment entry is retired" in script
    assert script.index("exit 64") < script.index("expected_old_revision=")


def test_identity_attestation_protocol_failure_is_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenOpener:
        def open(self, *_args: object, **_kwargs: object) -> None:
            raise http.client.BadStatusLine("not-http")

    monkeypatch.setattr(
        deployment_manifest.urllib.request,
        "build_opener",
        lambda *_args: BrokenOpener(),
    )

    with pytest.raises(ValueError, match="identity attestation is unavailable"):
        deployment_manifest._fetch_identity_attestation()


def _deployment_fixture(
    tmp_path: Path,
) -> tuple[Path, Path, Path, Path, Path]:
    project = tmp_path / "project"
    for relative in (
        "backend/src/os_agent_system/__init__.py",
        "backend/src/os_agent_system/package.py",
        "backend/migrations/revision.py",
        "backend/alembic.ini",
        "backend/pyproject.toml",
        "backend/uv.lock",
        "web/dist/index.html",
        "web/package.json",
        "web/pnpm-lock.yaml",
        "infra/nginx/app.conf",
        "infra/systemd/app.service",
        "infra/postgres/least-privilege.sql",
    ):
        path = project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(relative, encoding="utf-8")
    consent = tmp_path / "pilot-consent.md"
    consent.write_text("# consent\n", encoding="utf-8")
    workbook = tmp_path / "content-v1.9.xlsx"
    workbook.write_bytes(b"workbook")
    assets = tmp_path / "content.assets"
    assets.mkdir()
    (assets / "diagram.png").write_bytes(b"diagram")
    approval = tmp_path / "teacher-approval-v1.9.json"
    approval.write_text('{"decision":"approved"}', encoding="utf-8")
    return project, consent, workbook, assets, approval


def _runtime_package_fixture(project: Path) -> tuple[Path, Path]:
    source = project / "backend/src/os_agent_system"
    runtime = (
        project
        / "backend/.venv/lib/python3.12/site-packages/os_agent_system"
    )
    shutil.copytree(source, runtime)
    return runtime, runtime / "__init__.py"


def _runtime_attestation_fixture(
    runtime_package: Path,
    runtime_origin: Path,
    *,
    revision: str = EXPECTED_ALEMBIC_REVISION,
    required_content_asset_sha256s: tuple[str, ...] = (),
    runtime_asset_roots: tuple[Path, ...] = (),
) -> dict[str, object]:
    files = [
        path
        for path in runtime_package.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    ]
    component = deployment_manifest._logical_component_digest(
        [
            (path.relative_to(runtime_package).as_posix(), path)
            for path in files
        ]
    )
    return {
        "schema_version": "os-agent-runtime-attestation-v1",
        "process_id": os.getpid(),
        "process_started_at": "2026-08-29T00:00:00+00:00",
        "package_root": str(runtime_package.resolve()),
        "import_origin": str(runtime_origin.resolve()),
        "package_sha256": component["sha256"],
        "package_file_count": component["file_count"],
        "startup_package_sha256": component["sha256"],
        "startup_package_file_count": component["file_count"],
        "startup_import_origin": str(runtime_origin.resolve()),
        "startup_process_started_at": "2026-08-29T00:00:00+00:00",
        "current_disk_package_sha256": component["sha256"],
        "current_disk_package_file_count": component["file_count"],
        "alembic_revision": revision,
        "database_content_asset_sha256s": list(
            required_content_asset_sha256s
        ),
        "runtime_content_asset_roots": sorted(
            (
                {
                    "path": str(root.resolve()),
                    "assets_sha256": deployment_manifest.sha256_asset_tree(root)[0],
                    "file_count": deployment_manifest.sha256_asset_tree(root)[1],
                }
                for root in runtime_asset_roots
            ),
            key=lambda item: (item["assets_sha256"], item["path"]),
        ),
    }


def _identity_attestation_fixture(
    runtime_package: Path,
    runtime_origin: Path,
) -> dict[str, object]:
    payload = _runtime_attestation_fixture(runtime_package, runtime_origin)
    payload["schema_version"] = "os-agent-identity-attestation-v1"
    return payload


def test_backend_deployment_digest_binds_alembic_configuration(
    tmp_path: Path,
) -> None:
    project, consent, workbook, assets, approval = _deployment_fixture(
        tmp_path
    )
    first = build_deployment_manifest(
        project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
    )

    (project / "backend/alembic.ini").write_text(
        "[alembic]\nscript_location = unexpected\n",
        encoding="utf-8",
    )
    second = build_deployment_manifest(
        project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
    )

    assert (
        first["components"]["backend_runtime"]["sha256"]
        != second["components"]["backend_runtime"]["sha256"]
    )


def test_runtime_receipt_rejects_matching_package_outside_site_packages(
    tmp_path: Path,
) -> None:
    project, *_ = _deployment_fixture(tmp_path)
    source = project / "backend/src/os_agent_system"
    fake_runtime = project / "backend/.venv/fake/os_agent_system"
    shutil.copytree(source, fake_runtime)
    attestation = _runtime_attestation_fixture(
        fake_runtime,
        fake_runtime / "__init__.py",
    )

    receipt = deployment_manifest._runtime_package_receipt(
        project,
        attestation,
    )

    assert receipt["status"] == "blocked"
    assert receipt["checks"]["within_application_venv"] is False


def test_runtime_receipt_rejects_old_loaded_worker_over_new_disk_package(
    tmp_path: Path,
) -> None:
    project, *_ = _deployment_fixture(tmp_path)
    runtime_package, runtime_origin = _runtime_package_fixture(project)
    attestation = _runtime_attestation_fixture(
        runtime_package,
        runtime_origin,
    )
    attestation["startup_package_sha256"] = "0" * 64

    receipt = deployment_manifest._runtime_package_receipt(
        project,
        attestation,
    )

    assert receipt["status"] == "blocked"
    assert receipt["checks"]["startup_package_digest"] is False
    assert receipt["checks"]["current_disk_package_digest"] is True


def test_deployment_manifest_binds_complete_teacher_approved_content(
    tmp_path: Path,
) -> None:
    project, consent, workbook, assets, approval = _deployment_fixture(
        tmp_path
    )
    first = build_deployment_manifest(
        project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
    )

    (assets / "diagram.png").write_bytes(b"changed")
    second = build_deployment_manifest(
        project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
    )

    components = first["components"]
    assert isinstance(components, dict)
    assert {
        "content_workbook",
        "content_assets",
        "teacher_approval",
    }.issubset(components)
    assert (
        first["content_binding"]["workbook_sha256"]
        == components["content_workbook"]["sha256"]
    )
    assert len(first["content_binding"]["assets_sha256"]) == 64
    assert (
        components["content_assets"]["sha256"]
        != second["components"]["content_assets"]["sha256"]
    )


def test_target_receipt_rehashes_deployed_files_and_effective_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, consent, workbook, assets, approval = _deployment_fixture(
        tmp_path
    )
    legacy_assets = tmp_path / "legacy.assets"
    legacy_assets.mkdir()
    (legacy_assets / "legacy.png").write_bytes(b"legacy")
    manifest = build_deployment_manifest(
        project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        content_asset_roots=(legacy_assets,),
        teacher_approval=approval,
    )
    manifest_path = tmp_path / "deployment-manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    manifest_path.chmod(0o600)
    installed_systemd = tmp_path / "etc/systemd/system"
    installed_systemd.mkdir(parents=True)
    for source in (project / "infra/systemd").iterdir():
        shutil.copy2(source, installed_systemd / source.name)
    effective_nginx = tmp_path / "nginx-T.txt"
    effective_nginx.write_text(
        """
        server {
            listen 443 ssl;
            server_name os.uplinkwolf.cn;
            ssl_certificate /etc/ssl/fullchain.pem;
            ssl_certificate_key /etc/ssl/private.pem;
            root PROJECT_WEB_DIST;
            location / {
                try_files $uri $uri/ /index.html;
            }
                location /api/ {
                    proxy_pass http://127.0.0.1:8010/api/;
                }
                location ^~ /api/v1/auth/ {
                    proxy_pass http://127.0.0.1:8011;
                }
                location ^~ /api/v1/admin/roles/ {
                    proxy_pass http://127.0.0.1:8011;
                }
        }
        server {
            listen 80;
            server_name os.uplinkwolf.cn;
            return 308 https://$host$request_uri;
        }
        """,
        encoding="utf-8",
    )
    effective_nginx.write_text(
        effective_nginx.read_text(encoding="utf-8").replace(
            "PROJECT_WEB_DIST",
            str((project / "web/dist").resolve()),
        ),
        encoding="utf-8",
    )
    effective_nginx.chmod(0o600)
    environment = tmp_path / "os-agent.env"
    environment.write_text(
        "\n".join(
            (
                "OS_AGENT_ENVIRONMENT=production",
                (
                    "OS_AGENT_DATABASE_URL=postgresql+psycopg://"
                    "os_agent_runtime@127.0.0.1:5432/os_agent"
                ),
                (
                    "OS_AGENT_IDENTITY_DATABASE_URL=postgresql+psycopg://"
                    "os_agent_identity@127.0.0.1:5432/os_agent"
                ),
                'OS_AGENT_CORS_ORIGINS=["https://os.uplinkwolf.cn"]',
                f"OS_AGENT_CONTENT_WORKBOOK={workbook.resolve()}",
                f"OS_AGENT_CONTENT_ASSETS={assets.resolve()}",
                "OS_AGENT_EXAM_408_STAGE_SOURCE_IDS=[]",
                (
                    "OS_AGENT_CONTENT_ASSET_ROOTS="
                    f"'[\"{legacy_assets.resolve()}\"]'"
                ),
                (
                    "OS_AGENT_PILOT_CONSENT_DOCUMENT_FILE="
                    f"{consent.resolve()}"
                ),
                f"OS_AGENT_PILOT_CONSENT_POLICY_SHA256={'a' * 64}",
                "OS_AGENT_MODEL_PROVIDER=qwen",
                (
                    "OS_AGENT_MODEL_API_BASE="
                    "https://dashscope.aliyuncs.com/compatible-mode/v1"
                ),
                "OS_AGENT_MODEL_BASE_MODEL=qwen3.8-flash",
                "OS_AGENT_MODEL_FAST_MODEL=qwen3.8-flash",
                "OS_AGENT_MODEL_STRONG_MODEL=qwen3.8-flash",
            )
        ),
        encoding="utf-8",
    )
    environment.chmod(0o600)
    runtime_package, runtime_origin = _runtime_package_fixture(project)
    legacy_digest = next(
        entry["assets_sha256"]
        for entry in manifest["content_asset_roots"]
        if entry["assets_sha256"]
        != manifest["content_binding"]["assets_sha256"]
    )
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_runtime_attestation",
        lambda: _runtime_attestation_fixture(
            runtime_package,
            runtime_origin,
            required_content_asset_sha256s=(legacy_digest,),
            runtime_asset_roots=(assets, legacy_assets),
        ),
    )
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: _identity_attestation_fixture(runtime_package, runtime_origin),
    )

    receipt = build_target_deployment_receipt(
        manifest_path,
        project_root=project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        content_asset_roots=(legacy_assets,),
        teacher_approval=approval,
        installed_systemd_directory=installed_systemd,
        effective_nginx_config=effective_nginx,
        environment_file=environment,
    )

    assert receipt["status"] == "passed"
    assert receipt["release_gate_eligible"] is True
    assert all(receipt["component_matches"].values())
    assert receipt["effective_nginx"]["status"] == "verified"
    assert receipt["environment_config"]["status"] == "verified"
    assert receipt["runtime_package"]["status"] == "verified"
    assert receipt["identity_package"]["status"] == "verified"
    assert receipt["database_revision"]["status"] == "verified"
    assert receipt["asset_root_matches"] is True
    assert receipt["required_asset_roots_match"] is True
    assert receipt["database_content_asset_sha256s"] == [legacy_digest]
    assert len(receipt["content_asset_roots"]) == 2

    # Pending/approved content metadata must match on the target, even when
    # every component common to both modes still hashes identically.
    original_manifest = manifest_path.read_text()
    for source_pending in (True, False):
        variant = json.loads(original_manifest)
        if source_pending:
            variant["content_binding"].update(
                teacher_review_status="pending", teacher_approval_sha256=None,
            )
            variant["components"].pop("teacher_approval")
        manifest_path.write_text(json.dumps(variant))
        mismatched = build_target_deployment_receipt(
            manifest_path, project_root=project, consent_document=consent,
            content_workbook=workbook, content_assets=assets,
            content_asset_roots=(legacy_assets,),
            teacher_approval=approval if source_pending else None,
            teacher_review_pending=not source_pending,
            installed_systemd_directory=installed_systemd,
            effective_nginx_config=effective_nginx, environment_file=environment,
        )
        assert mismatched["release_gate_eligible"] is False
    manifest_path.write_text(original_manifest)

    stale_identity = _identity_attestation_fixture(
        runtime_package,
        runtime_origin,
    )
    stale_identity["startup_package_sha256"] = "0" * 64
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: stale_identity,
    )
    identity_mismatch = build_target_deployment_receipt(
        manifest_path,
        project_root=project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        content_asset_roots=(legacy_assets,),
        teacher_approval=approval,
        installed_systemd_directory=installed_systemd,
        effective_nginx_config=effective_nginx,
        environment_file=environment,
    )
    assert identity_mismatch["status"] == "blocked"
    assert identity_mismatch["release_gate_eligible"] is False
    assert identity_mismatch["identity_package"]["status"] == "blocked"
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: _identity_attestation_fixture(runtime_package, runtime_origin),
    )

    missing_root = build_target_deployment_receipt(
        manifest_path,
        project_root=project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
        installed_systemd_directory=installed_systemd,
        effective_nginx_config=effective_nginx,
        environment_file=environment,
    )
    assert missing_root["status"] == "blocked"
    assert missing_root["asset_root_matches"] is False
    assert missing_root["environment_config"]["checks"][
        "asset_roots_exact"
    ] is False

    (runtime_package / "package.py").write_text(
        "stale runtime",
        encoding="utf-8",
    )
    stale_runtime = build_target_deployment_receipt(
        manifest_path,
        project_root=project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        content_asset_roots=(legacy_assets,),
        teacher_approval=approval,
        installed_systemd_directory=installed_systemd,
        effective_nginx_config=effective_nginx,
        environment_file=environment,
    )
    assert stale_runtime["status"] == "blocked"
    assert stale_runtime["runtime_package"]["status"] == "blocked"
    shutil.copy2(
        project / "backend/src/os_agent_system/package.py",
        runtime_package / "package.py",
    )

    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_runtime_attestation",
        lambda: _runtime_attestation_fixture(
            runtime_package,
            runtime_origin,
            revision="c4e6a8b2d4f6",
            required_content_asset_sha256s=(legacy_digest,),
            runtime_asset_roots=(assets, legacy_assets),
        ),
    )
    stale_database = build_target_deployment_receipt(
        manifest_path,
        project_root=project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        content_asset_roots=(legacy_assets,),
        teacher_approval=approval,
        installed_systemd_directory=installed_systemd,
        effective_nginx_config=effective_nginx,
        environment_file=environment,
    )
    assert stale_database["status"] == "blocked"
    assert stale_database["database_revision"]["status"] == "blocked"
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_runtime_attestation",
        lambda: _runtime_attestation_fixture(
            runtime_package,
            runtime_origin,
            required_content_asset_sha256s=(legacy_digest,),
            runtime_asset_roots=(assets, legacy_assets),
        ),
    )

    single_root_manifest = build_deployment_manifest(
        project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
    )
    single_root_manifest_path = tmp_path / "single-root-manifest.json"
    single_root_manifest_path.write_text(
        json.dumps(single_root_manifest),
        encoding="utf-8",
    )
    single_root_manifest_path.chmod(0o600)
    environment.write_text(
        "\n".join(
            line
            for line in environment.read_text(encoding="utf-8").splitlines()
            if not line.startswith("OS_AGENT_CONTENT_ASSET_ROOTS=")
        ),
        encoding="utf-8",
    )
    environment.chmod(0o600)
    self_consistent_but_incomplete = build_target_deployment_receipt(
        single_root_manifest_path,
        project_root=project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
        installed_systemd_directory=installed_systemd,
        effective_nginx_config=effective_nginx,
        environment_file=environment,
    )
    assert self_consistent_but_incomplete["asset_root_matches"] is True
    assert self_consistent_but_incomplete["environment_config"]["checks"][
        "asset_roots_exact"
    ] is True
    assert self_consistent_but_incomplete["required_asset_roots_match"] is False
    assert self_consistent_but_incomplete["status"] == "blocked"

    (project / "web/dist/index.html").write_text("tampered", encoding="utf-8")
    blocked = build_target_deployment_receipt(
        manifest_path,
        project_root=project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        content_asset_roots=(legacy_assets,),
        teacher_approval=approval,
        installed_systemd_directory=installed_systemd,
        effective_nginx_config=effective_nginx,
        environment_file=environment,
    )
    assert blocked["status"] == "blocked"
    assert blocked["component_matches"]["frontend_dist"] is False
    assert blocked["release_gate_eligible"] is False


def test_nginx_receipt_rejects_checks_scattered_across_other_server_blocks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, consent, workbook, assets, approval = _deployment_fixture(
        tmp_path
    )
    manifest = build_deployment_manifest(
        project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
    )
    manifest_path = tmp_path / "deployment-manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    manifest_path.chmod(0o600)
    installed_systemd = tmp_path / "etc/systemd/system"
    installed_systemd.mkdir(parents=True)
    for source in (project / "infra/systemd").iterdir():
        shutil.copy2(source, installed_systemd / source.name)
    effective_nginx = tmp_path / "nginx-T.txt"
    effective_nginx.write_text(
        f"""
        server {{
            listen 443 ssl;
            server_name os.uplinkwolf.cn;
            ssl_certificate /etc/ssl/fullchain.pem;
            ssl_certificate_key /etc/ssl/private.pem;
            root /wrong/dist;
        }}
        server {{
            listen 443 ssl;
            server_name decoy.example;
            root {(project / "web/dist").resolve()};
            location / {{ try_files $uri $uri/ /index.html; }}
            location /api/ {{
                proxy_pass http://127.0.0.1:8010/api/;
            }}
        }}
        server {{
            listen 80;
            server_name os.uplinkwolf.cn;
            return 308 https://$host$request_uri;
        }}
        """,
        encoding="utf-8",
    )
    effective_nginx.chmod(0o600)
    environment = tmp_path / "os-agent.env"
    environment.write_text(
        "\n".join(
            (
                "OS_AGENT_ENVIRONMENT=production",
                (
                    "OS_AGENT_DATABASE_URL=postgresql+psycopg://"
                    "os_agent_runtime@127.0.0.1:5432/os_agent"
                ),
                (
                    "OS_AGENT_IDENTITY_DATABASE_URL=postgresql+psycopg://"
                    "os_agent_identity@127.0.0.1:5432/os_agent"
                ),
                'OS_AGENT_CORS_ORIGINS=["https://os.uplinkwolf.cn"]',
                f"OS_AGENT_CONTENT_WORKBOOK={workbook.resolve()}",
                f"OS_AGENT_CONTENT_ASSETS={assets.resolve()}",
                "OS_AGENT_EXAM_408_STAGE_SOURCE_IDS=[]",
                (
                    "OS_AGENT_PILOT_CONSENT_DOCUMENT_FILE="
                    f"{consent.resolve()}"
                ),
                f"OS_AGENT_PILOT_CONSENT_POLICY_SHA256={'a' * 64}",
                "OS_AGENT_MODEL_PROVIDER=qwen",
                (
                    "OS_AGENT_MODEL_API_BASE="
                    "https://dashscope.aliyuncs.com/compatible-mode/v1"
                ),
                "OS_AGENT_MODEL_BASE_MODEL=qwen3.8-flash",
                "OS_AGENT_MODEL_FAST_MODEL=qwen3.8-flash",
                "OS_AGENT_MODEL_STRONG_MODEL=qwen3.8-flash",
            )
        ),
        encoding="utf-8",
    )
    environment.chmod(0o600)
    runtime_package, runtime_origin = _runtime_package_fixture(project)
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_runtime_attestation",
        lambda: _runtime_attestation_fixture(
            runtime_package,
            runtime_origin,
            runtime_asset_roots=(assets,),
        ),
    )
    monkeypatch.setattr(
        deployment_manifest,
        "_fetch_identity_attestation",
        lambda: _identity_attestation_fixture(runtime_package, runtime_origin),
    )

    receipt = build_target_deployment_receipt(
        manifest_path,
        project_root=project,
        consent_document=consent,
        content_workbook=workbook,
        content_assets=assets,
        teacher_approval=approval,
        installed_systemd_directory=installed_systemd,
        effective_nginx_config=effective_nginx,
        environment_file=environment,
    )

    assert receipt["status"] == "blocked"
    assert receipt["effective_nginx"]["checks"][
        "dedicated_https_server"
    ] is False


def test_env_parser_strips_surrounding_quotes(tmp_path: Path) -> None:
    """出征 systemd 语义: EnvironmentFile 里单/双引号会被剥掉。

    生产 /etc/os-agent/os-agent.env 为保证 bash `source` 安全, 把 JSON 数组值
    写成单引号包裹形式; 运行时经 systemd EnvironmentFile 剥引号后实际值为
    `["https://os.uplinkwolf.cn"]`. 解析器必须对齐该语义, 否则校验误判 blocked.
    """
    consent = tmp_path / "pilot-consent.md"
    consent.write_text("# consent\n", encoding="utf-8")
    workbook = tmp_path / "content-v1.9.xlsx"
    workbook.write_bytes(b"workbook")
    assets = tmp_path / "content.assets"
    assets.mkdir()
    environment = tmp_path / "os-agent.env"
    environment.write_text(
        "\n".join(
            (
                "OS_AGENT_ENVIRONMENT=production",
                (
                    "OS_AGENT_DATABASE_URL=postgresql+psycopg://"
                    "os_agent_runtime@127.0.0.1:5432/os_agent"
                ),
                (
                    "OS_AGENT_IDENTITY_DATABASE_URL=postgresql+psycopg://"
                    "os_agent_identity@127.0.0.1:5432/os_agent"
                ),
                # bash 风格: 单引号包裹 JSON 数组值, systemd 剥引号后为 []-JSON。
                'OS_AGENT_CORS_ORIGINS=\'["https://os.uplinkwolf.cn"]\'',
                f"OS_AGENT_CONTENT_WORKBOOK={workbook.resolve()}",
                f"OS_AGENT_CONTENT_ASSETS={assets.resolve()}",
                "OS_AGENT_EXAM_408_STAGE_SOURCE_IDS=[]",
                (f"OS_AGENT_PILOT_CONSENT_DOCUMENT_FILE={consent.resolve()}"),
                f"OS_AGENT_PILOT_CONSENT_POLICY_SHA256={'a' * 64}",
                "OS_AGENT_MODEL_PROVIDER=qwen",
                (
                    "OS_AGENT_MODEL_API_BASE="
                    "https://dashscope.aliyuncs.com/compatible-mode/v1"
                ),
                "OS_AGENT_MODEL_BASE_MODEL=qwen3.8-flash",
                "OS_AGENT_MODEL_FAST_MODEL=qwen3.8-flash",
                "OS_AGENT_MODEL_STRONG_MODEL=qwen3.8-flash",
            )
        ),
        encoding="utf-8",
    )
    environment.chmod(0o600)

    parsed = _parse_environment_file(
        environment,
        content_workbook=workbook,
        content_assets=assets,
        consent_document=consent,
    )
    assert parsed["checks"]["cors_origin"] is True
    assert parsed["checks"]["identity_database"] is True
    assert parsed["checks"]["strong_model"] is True
    assert parsed["status"] == "verified"

    without_identity = environment.read_text(encoding="utf-8").replace(
        (
            "OS_AGENT_IDENTITY_DATABASE_URL=postgresql+psycopg://"
            "os_agent_identity@127.0.0.1:5432/os_agent\n"
        ),
        "",
    )
    environment.write_text(without_identity, encoding="utf-8")
    environment.chmod(0o600)
    blocked = _parse_environment_file(
        environment,
        content_workbook=workbook,
        content_assets=assets,
        consent_document=consent,
    )
    assert blocked["checks"]["identity_database"] is False
    assert blocked["status"] == "blocked"


def test_env_parser_accepts_release_asset_tree_as_an_additional_root(
    tmp_path: Path,
) -> None:
    consent = tmp_path / "pilot-consent.md"
    consent.write_text("# consent\n", encoding="utf-8")
    workbook = tmp_path / "wangdao.xlsx"
    workbook.write_bytes(b"wangdao")
    legacy_assets = tmp_path / "v1.9.assets"
    release_assets = tmp_path / "wangdao.assets"
    legacy_assets.mkdir()
    release_assets.mkdir()
    environment = tmp_path / "os-agent.env"
    environment.write_text(
        "\n".join(
            (
                "OS_AGENT_ENVIRONMENT=production",
                (
                    "OS_AGENT_DATABASE_URL=postgresql+psycopg://"
                    "os_agent_runtime@127.0.0.1:5432/os_agent"
                ),
                (
                    "OS_AGENT_IDENTITY_DATABASE_URL=postgresql+psycopg://"
                    "os_agent_identity@127.0.0.1:5432/os_agent"
                ),
                'OS_AGENT_CORS_ORIGINS=["https://os.uplinkwolf.cn"]',
                f"OS_AGENT_CONTENT_WORKBOOK={workbook.resolve()}",
                f"OS_AGENT_CONTENT_ASSETS={legacy_assets.resolve()}",
                "OS_AGENT_EXAM_408_STAGE_SOURCE_IDS=[]",
                (
                    "OS_AGENT_CONTENT_ASSET_ROOTS="
                    f"'[\"{release_assets.resolve()}\"]'"
                ),
                f"OS_AGENT_PILOT_CONSENT_DOCUMENT_FILE={consent.resolve()}",
                f"OS_AGENT_PILOT_CONSENT_POLICY_SHA256={'a' * 64}",
                "OS_AGENT_MODEL_PROVIDER=qwen",
                (
                    "OS_AGENT_MODEL_API_BASE="
                    "https://dashscope.aliyuncs.com/compatible-mode/v1"
                ),
                "OS_AGENT_MODEL_BASE_MODEL=qwen3.8-flash",
                "OS_AGENT_MODEL_FAST_MODEL=qwen3.8-flash",
                "OS_AGENT_MODEL_STRONG_MODEL=qwen3.8-flash",
            )
        ),
        encoding="utf-8",
    )
    environment.chmod(0o600)

    parsed = _parse_environment_file(
        environment,
        content_workbook=workbook,
        content_assets=release_assets,
        content_asset_roots=(legacy_assets, release_assets),
        consent_document=consent,
    )

    assert parsed["checks"]["assets_path"] is True
    assert parsed["checks"]["asset_roots_shape"] is True
    assert parsed["checks"]["asset_roots_exact"] is True
    assert parsed["status"] == "verified"

    unexpected_roots = _parse_environment_file(
        environment,
        content_workbook=workbook,
        content_assets=release_assets,
        content_asset_roots=(release_assets,),
        consent_document=consent,
    )
    assert unexpected_roots["checks"]["assets_path"] is True
    assert unexpected_roots["checks"]["asset_roots_exact"] is False
    assert unexpected_roots["status"] == "blocked"


def test_nginx_receipt_accepts_location_nested_http_redirect(
    tmp_path: Path,
) -> None:
    """出征 nginx 语义: 为保留 ACME 挑战免跳转, HTTP 80 的 `return 308` 放在
    `location / {}` 内而非 server 顶层--校验器应识别嵌套形式(意图等价于
    该 HTTP server 把请求跳转到 HTTPS), 否则会对正确加固的部署误判 blocked.
    """
    web_dist = tmp_path / "web" / "dist"
    web_dist.mkdir(parents=True)
    effective_nginx = tmp_path / "nginx-T.txt"
    effective_nginx.write_text(
        """
        server {
            listen 80;
            listen [::]:80;
            server_name os.uplinkwolf.cn;
            location ^~ /.well-known/acme-challenge/ {
                root /var/lib/letsencrypt;
            }
            location / {
                return 308 https://$host$request_uri;
            }
        }
        """,
        encoding="utf-8",
    )
    effective_nginx.chmod(0o600)

    verified = _verify_effective_nginx(
        effective_nginx,
        expected_web_dist=web_dist.resolve(),
    )
    assert verified["checks"]["dedicated_http_redirect"] is True
