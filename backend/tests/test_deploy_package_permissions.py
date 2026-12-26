from __future__ import annotations

import stat
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PERMISSION_SCRIPT = (
    PROJECT_ROOT / "infra/scripts/os-agent-normalize-package-permissions.sh"
)


def test_package_permissions_become_service_readable_without_touching_siblings(
    tmp_path: Path,
) -> None:
    package = tmp_path / "site-packages/os_agent_system"
    package.mkdir(parents=True, mode=0o700)
    package_file = package / "__init__.py"
    package_file.write_text("VERSION = 'test'\n", encoding="utf-8")
    package_file.chmod(0o600)
    dist_info = tmp_path / "site-packages/os_agent_system-0.1.0.dist-info"
    dist_info.mkdir(mode=0o700)
    metadata = dist_info / "METADATA"
    metadata.write_text("Name: os-agent-system\n", encoding="utf-8")
    metadata.chmod(0o600)
    sibling = tmp_path / "site-packages/unrelated.txt"
    sibling.write_text("private\n", encoding="utf-8")
    sibling.chmod(0o600)

    completed = subprocess.run(
        ["bash", str(PERMISSION_SCRIPT), str(package), str(dist_info)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert stat.S_IMODE(package.stat().st_mode) == 0o755
    assert stat.S_IMODE(package_file.stat().st_mode) == 0o644
    assert stat.S_IMODE(dist_info.stat().st_mode) == 0o755
    assert stat.S_IMODE(metadata.stat().st_mode) == 0o644
    assert stat.S_IMODE(sibling.stat().st_mode) == 0o600
    assert completed.stdout.strip() == (
        "package_permissions=normalized directories=2 files=2"
    )
