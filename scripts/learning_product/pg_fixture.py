"""Fresh databases inside the owned, socket-only lesson QA cluster."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from os_agent_system.core.database import Base, Database


def owned_database():
    value = os.environ.get("LEARNING_PRODUCT_PG_SOCKET")
    if not value:
        raise ValueError("Requires the owned socket-only lesson QA cluster")
    socket = Path(value)
    root = socket.parent
    if (not root.name.startswith("os-agent-lesson-pg-") or root.parent != Path("/private/tmp")
            or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077
            or socket.resolve() != socket):
        raise ValueError("Unexpected PostgreSQL QA target")
    name = f"lesson_{uuid4().hex}"
    url = URL.create("postgresql+psycopg", username="os_agent_fixture_admin",
        database="postgres", query={"host": str(socket), "port": "55437"})
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    instance = Database(url.set(database=name).render_as_string(hide_password=False))
    Base.metadata.create_all(instance.engine)
    with instance.engine.begin() as connection:
        for role in ("os_agent_runtime", "os_agent_identity"):
            if not connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname=:name"),
                                     {"name": role}):
                connection.execute(text(f'CREATE ROLE "{role}" NOLOGIN'))
    subprocess.run(["psql", "-X", "--single-transaction", "-h", str(socket),
        "-p", "55437", "-U", "os_agent_fixture_admin", "-d", name,
        "-v", "ON_ERROR_STOP=1", "-f", str(Path(__file__).resolve().parents[2]
            / "infra/postgres/identity-boundary.sql")], capture_output=True, check=True, timeout=30)
    yield instance
    instance.engine.dispose()  # Retain every disposable database; runner stops cluster.
