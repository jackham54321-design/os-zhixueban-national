from __future__ import annotations

from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session


def get_db_session(request: Request) -> Generator[Session, None, None]:
    yield from request.app.state.database.session()


DbSession = Annotated[Session, Depends(get_db_session)]
