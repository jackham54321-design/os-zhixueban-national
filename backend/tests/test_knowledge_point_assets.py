from __future__ import annotations

import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from test_exam_408_api import _create_distinct_exam_408_version

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentAsset,
    ContentVersion,
    CoursePathContentBinding,
)
from os_agent_system.modules.content.validator import sha256_asset_tree

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _seed_asset_path(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
    *,
    manifest_sha256: str | None = None,
    relative_path: str = "knowledge/ch01/figure.png",
    asset_bytes: bytes = PNG_BYTES,
) -> tuple[str, bytes, dict[str, str]]:
    assets_root = tmp_path / "configured-assets"
    assets_root.mkdir()
    asset_path = assets_root / relative_path
    asset_path.parent.mkdir(parents=True, exist_ok=True)
    asset_path.write_bytes(asset_bytes)
    wangdao = _create_distinct_exam_408_version(
        database,
        seeded_ids,
        asset_relative_path=relative_path,
        asset_sha256=(
            manifest_sha256
            if manifest_sha256 is not None
            else hashlib.sha256(asset_bytes).hexdigest()
        ),
    )
    with database.session_factory.begin() as session:
        version = session.get(ContentVersion, wangdao["content_version_id"])
        assert version is not None
        version.assets_sha256 = sha256_asset_tree(assets_root)[0]
    client.app.state.settings.content_assets = assets_root
    client.app.state.settings.exam_408_stage_source_ids = [
        wangdao["stage_source_id"]
    ]
    point = client.get(
        f"/api/v1/learning/knowledge-points/{wangdao['point_source_id']}",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": wangdao["stage_source_id"],
            "path_type": "exam_408",
        },
    )
    assert point.status_code == 200
    asset_url = point.json()["teaching_blocks"][1]["asset_url"]
    assert isinstance(asset_url, str)
    return asset_url, asset_bytes, wangdao


def test_multiple_content_versions_keep_independent_asset_roots(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    legacy_root = tmp_path / "legacy-assets"
    wangdao_root = tmp_path / "wangdao-assets"
    (legacy_root / "legacy").mkdir(parents=True)
    (legacy_root / "legacy/figure.png").write_bytes(PNG_BYTES + b"legacy")
    wangdao_asset = wangdao_root / "knowledge/ch01/figure.png"
    wangdao_asset.parent.mkdir(parents=True)
    wangdao_asset.write_bytes(PNG_BYTES)
    wangdao = _create_distinct_exam_408_version(
        database,
        seeded_ids,
        asset_relative_path="knowledge/ch01/figure.png",
        asset_sha256=hashlib.sha256(PNG_BYTES).hexdigest(),
    )
    legacy_digest = sha256_asset_tree(legacy_root)[0]
    wangdao_digest = sha256_asset_tree(wangdao_root)[0]
    with database.session_factory.begin() as session:
        legacy_version = session.get(ContentVersion, seeded_ids["content_version_id"])
        wangdao_version = session.get(ContentVersion, wangdao["content_version_id"])
        assert legacy_version is not None
        assert wangdao_version is not None
        legacy_version.assets_sha256 = legacy_digest
        wangdao_version.assets_sha256 = wangdao_digest
    client.app.state.settings.content_assets = legacy_root
    client.app.state.settings.content_asset_roots = [wangdao_root]
    client.app.state.settings.exam_408_stage_source_ids = [
        wangdao["stage_source_id"]
    ]

    point = client.get(
        f"/api/v1/learning/knowledge-points/{wangdao['point_source_id']}",
        params={
            "course_id": seeded_ids["course_id"],
            "stage_source_id": wangdao["stage_source_id"],
            "path_type": "exam_408",
        },
    )
    assert point.status_code == 200
    response = client.get(point.json()["teaching_blocks"][1]["asset_url"])

    assert response.status_code == 200
    assert response.content == PNG_BYTES
    capabilities = client.get("/api/v1/system/capabilities").json()["content"]
    assert capabilities["configured_root_count"] == 2
    assert capabilities["existing_root_count"] == 2
    assert capabilities["indexed_tree_count"] == 2


def test_knowledge_point_asset_returns_only_the_bound_verified_file(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, asset_bytes, _ = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )

    response = client.get(asset_url)

    expected_sha256 = hashlib.sha256(asset_bytes).hexdigest()
    assert response.status_code == 200
    assert response.content == asset_bytes
    assert response.headers["content-type"] == "image/png"
    assert response.headers["etag"] == f'"{expected_sha256}"'
    assert response.headers["cache-control"] == "private, max-age=300"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_image_extension_with_non_image_bytes_is_rejected(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, _ = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
        asset_bytes=b"<svg onload='alert(1)'></svg>",
    )

    response = client.get(asset_url)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "knowledge_point_asset_not_found"


def test_asset_hash_mismatch_is_rejected(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, _ = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
        manifest_sha256="0" * 64,
    )

    response = client.get(asset_url)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "knowledge_point_asset_not_found"


def test_asset_path_cannot_escape_the_configured_root(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, _ = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
        relative_path="../outside.png",
    )

    response = client.get(asset_url)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "knowledge_point_asset_not_found"


def test_pending_or_cross_point_asset_is_not_readable(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, wangdao = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )
    with database.session_factory.begin() as session:
        asset = session.scalar(
            select(ContentAsset).where(
                ContentAsset.content_version_id == wangdao["content_version_id"]
            )
        )
        assert asset is not None
        asset.review_status = "pending"
        asset.knowledge_point_source_id = "WD408-KP-OTHER"

    response = client.get(asset_url)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "knowledge_point_asset_not_found"


def test_asset_from_another_content_version_is_not_readable(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, wangdao = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )
    with database.session_factory.begin() as session:
        asset = session.scalar(
            select(ContentAsset).where(
                ContentAsset.content_version_id == wangdao["content_version_id"]
            )
        )
        assert asset is not None
        asset.content_version_id = seeded_ids["content_version_id"]

    response = client.get(asset_url)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "knowledge_point_asset_not_found"


def test_cross_scope_asset_is_not_readable(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, wangdao = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )
    with database.session_factory.begin() as session:
        asset = session.scalar(
            select(ContentAsset).where(
                ContentAsset.content_version_id == wangdao["content_version_id"]
            )
        )
        assert asset is not None
        asset.asset_scope = "question"
        asset.question_source_id = wangdao["question_source_id"]

    response = client.get(asset_url)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "knowledge_point_asset_not_found"


def test_cross_stage_request_is_not_readable(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, _ = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )

    response = client.get(
        asset_url.replace("WD408-STG-01-01", "WD408-STG-OTHER")
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "knowledge_point_asset_not_found"


def test_cross_course_request_is_rejected(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, _ = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )

    response = client.get(
        asset_url.replace(
            seeded_ids["course_id"],
            "00000000-0000-0000-0000-000000000000",
        )
    )

    assert response.status_code == 403


def test_missing_asset_file_is_rejected(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, wangdao = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )
    with database.session_factory.begin() as session:
        asset = session.scalar(
            select(ContentAsset).where(
                ContentAsset.content_version_id == wangdao["content_version_id"]
            )
        )
        assert asset is not None
        asset.primary_relative_path = "knowledge/ch01/not-present.png"

    response = client.get(asset_url)

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "knowledge_point_asset_not_found"


def test_concurrent_asset_reads_are_consistent(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, asset_bytes, _ = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )
    expected_etag = f'"{hashlib.sha256(asset_bytes).hexdigest()}"'

    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(lambda _: client.get(asset_url), range(12)))

    assert {response.status_code for response in responses} == {200}
    assert {response.content for response in responses} == {asset_bytes}
    assert {response.headers["etag"] for response in responses} == {
        expected_etag
    }


def test_asset_endpoint_fails_closed_after_binding_is_retired(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    tmp_path: Path,
) -> None:
    asset_url, _, wangdao = _seed_asset_path(
        client,
        database,
        seeded_ids,
        tmp_path,
    )
    with database.session_factory.begin() as session:
        binding = session.scalar(
            select(CoursePathContentBinding).where(
                CoursePathContentBinding.content_version_id
                == wangdao["content_version_id"]
            )
        )
        assert binding is not None
        binding.status = "retired"

    response = client.get(asset_url)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == (
        "exam_408_content_binding_unavailable"
    )
