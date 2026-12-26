from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest
import test_exam_training_postgres_integration as pg_tests
from scripts.original_408.run_postgres_training_checks import isolated_environment


def test_owned_runner_discards_inherited_libpq_routing_and_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "PGHOSTADDR",
        "PGSERVICE",
        "PGSERVICEFILE",
        "PGPASSWORD",
        "PGOPTIONS",
        "PGPASSFILE",
    ):
        monkeypatch.setenv(name, "synthetic-not-a-credential")
    monkeypatch.setenv("OS_AGENT_DATABASE_URL", "synthetic-not-a-database")
    env = isolated_environment(tmp_path)
    assert {name for name in env if name.startswith("PG")} == {"PGPASSFILE"}
    assert env["PGPASSFILE"] == str(tmp_path / "pgpass")
    assert (tmp_path / "pgpass").read_bytes() == b""
    assert (tmp_path / "pgpass").stat().st_mode & 0o077 == 0
    assert "OS_AGENT_DATABASE_URL" not in env


@pytest.mark.parametrize("name", ["PGHOSTADDR", "PGSERVICE", "PGPASSWORD", "PGOPTIONS"])
def test_direct_pg_fixture_rejects_inherited_settings_before_connection(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    monkeypatch.setenv(pg_tests.SOCKET_ENV, "/private/tmp/os-agent-exam-pg-uncreated/socket")
    monkeypatch.setenv(name, "synthetic-only")
    database = Mock(side_effect=AssertionError("must never attempt a connection"))
    monkeypatch.setattr(pg_tests, "Database", database)
    with pytest.raises(AssertionError, match="inherited libpq"):
        next(pg_tests.pg.__wrapped__())
    database.assert_not_called()
