from __future__ import annotations

import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
QUARANTINE_SCRIPT = (
    PROJECT_ROOT / "infra/scripts/os-agent-quarantine-appledouble.sh"
)


def test_appledouble_python_files_are_moved_to_recoverable_quarantine(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    versions = migrations / "versions"
    versions.mkdir(parents=True)
    (migrations / "env.py").write_text("value = 1\n", encoding="utf-8")
    (migrations / "._env.py").write_bytes(b"apple-double\0metadata")
    (versions / "123_revision.py").write_text("revision = '123'\n", encoding="utf-8")
    (versions / "._123_revision.py").write_bytes(b"nested\0metadata")
    quarantine = tmp_path / "quarantine"

    completed = subprocess.run(
        ["bash", str(QUARANTINE_SCRIPT), str(migrations), str(quarantine)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 0, completed.stderr
    assert (migrations / "env.py").read_text(encoding="utf-8") == "value = 1\n"
    assert (versions / "123_revision.py").read_text(encoding="utf-8") == (
        "revision = '123'\n"
    )
    assert not (migrations / "._env.py").exists()
    assert not (versions / "._123_revision.py").exists()
    assert (quarantine / "._env.py").read_bytes() == b"apple-double\0metadata"
    assert (quarantine / "versions/._123_revision.py").read_bytes() == (
        b"nested\0metadata"
    )
    assert completed.stdout.strip() == "appledouble_quarantined=2"
