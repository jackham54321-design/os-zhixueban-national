from __future__ import annotations

from pathlib import Path

from os_agent_system.core.config import Settings
from os_agent_system.modules.content.validator import sha256_asset_tree


def configured_content_asset_roots(settings: Settings) -> tuple[Path, ...]:
    configured = [
        *([settings.content_assets] if settings.content_assets is not None else []),
        *settings.content_asset_roots,
    ]
    roots: list[Path] = []
    for path in configured:
        try:
            resolved = path.resolve(strict=False)
        except OSError:
            continue
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


class ContentAssetRootRegistry:
    """Resolve immutable asset trees by the digest stored on a content version."""

    def __init__(self) -> None:
        self._signature: tuple[str, ...] = ()
        self._roots_by_sha256: dict[str, Path] = {}
        self._existing_root_count = 0

    def _refresh(self, settings: Settings) -> None:
        roots = configured_content_asset_roots(settings)
        signature = tuple(str(path) for path in roots)
        if signature == self._signature:
            return
        roots_by_sha256: dict[str, Path] = {}
        existing_root_count = 0
        for root in roots:
            try:
                if not root.is_dir():
                    continue
                digest, _ = sha256_asset_tree(root)
            except OSError:
                continue
            existing_root_count += 1
            roots_by_sha256.setdefault(digest, root)
        self._signature = signature
        self._roots_by_sha256 = roots_by_sha256
        self._existing_root_count = existing_root_count

    def root_for(self, settings: Settings, assets_sha256: str | None) -> Path | None:
        self._refresh(settings)
        if assets_sha256 is None:
            return None
        return self._roots_by_sha256.get(assets_sha256)

    def summary(self, settings: Settings) -> dict[str, int]:
        self._refresh(settings)
        return {
            "configured_root_count": len(self._signature),
            "existing_root_count": self._existing_root_count,
            "indexed_tree_count": len(self._roots_by_sha256),
        }
