from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, MetaData, create_engine, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Database:
    def __init__(self, url: str | URL, *, runtime: bool = False) -> None:
        resolved_url = make_url(url) if isinstance(url, str) else url
        sqlite = resolved_url.get_backend_name() == "sqlite"
        connect_args: dict[str, Any] = {"check_same_thread": False} if sqlite else {}
        pool_options: dict[str, Any] = {}
        if runtime and resolved_url.get_backend_name() == "postgresql":
            # Preserve role/search_path options. Do not constrain maintenance engines.
            existing = resolved_url.query.get("options", "")
            if not isinstance(existing, str):
                raise ValueError("Expected one PostgreSQL options parameter")
            connect_args["options"] = (
                f"{existing} -c idle_in_transaction_session_timeout=30000"
                " -c lock_timeout=10000"
            ).strip()
            connect_args["connect_timeout"] = 5
            pool_options["pool_timeout"] = 5
        self.engine: Engine = create_engine(
            resolved_url,
            pool_pre_ping=True,
            connect_args=connect_args,
            **pool_options,
        )
        if sqlite:
            event.listen(
                self.engine,
                "connect",
                _enable_sqlite_foreign_keys,
            )
        self.session_factory = sessionmaker(
            bind=self.engine,
            class_=Session,
            expire_on_commit=False,
            autoflush=False,
        )

    def session(self) -> Generator[Session, None, None]:
        with self.session_factory() as db_session:
            try:
                yield db_session
                db_session.commit()
            except Exception:
                db_session.rollback()
                raise


def _enable_sqlite_foreign_keys(
    dbapi_connection: object,
    connection_record: object,
) -> None:
    del connection_record
    cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    finally:
        cursor.close()
