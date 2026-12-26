from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fastapi import Request
from sqlalchemy import func, select

from os_agent_system.core import rate_limit as rate_limit_module
from os_agent_system.modules.identity.models import RateLimitWindow


def _make_request(database: Any) -> Request:
    """构造最小 Request 外壳，提供独立短事务所需的 app.state。"""
    app_shell = SimpleNamespace(
        state=SimpleNamespace(
            database=database,
            settings=SimpleNamespace(api_rate_limit_per_minute=1000),
        )
    )
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "raw_path": b"/",
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
        "app": app_shell,
    }
    return Request(scope)


def test_enforce_pilot_rate_limit_uses_standalone_transaction(
    database: Any,
    monkeypatch: Any,
) -> None:
    """pilot rate-limit upsert must run in a standalone short transaction.

    The counter must not hang on the request-scoped transaction, otherwise the
    SQLite write lock is held from request entry through the whole request.
    """
    captured: dict[str, Any] = {}

    original = rate_limit_module._increment_window

    def spy(db: Any, *, subject_id: str, scope: str, window_started_at: Any) -> int:
        captured["db"] = db
        captured["subject_id"] = subject_id
        captured["scope"] = scope
        return original(
            db,
            subject_id=subject_id,
            scope=scope,
            window_started_at=window_started_at,
        )

    monkeypatch.setattr(rate_limit_module, "_increment_window", spy)

    request = _make_request(database)
    request_db = database.session_factory()
    try:
        rate_limit_module.enforce_pilot_rate_limit(
            request,
            request_db,
            SimpleNamespace(user_id="rl-pilot-user"),
        )
    finally:
        request_db.close()

    # 核心断言: upsert 使用的不是请求级 session(修复前同一对象 -> 红灯)
    assert captured.get("db") is not None
    assert captured["db"] is not request_db
    assert captured["subject_id"] == "rl-pilot-user"
    assert captured["scope"] == "pilot"

    # 已提交可见: 独立连接应能看到计数(修复前 upsert 未提交 -> 红灯)
    with database.session_factory() as check:
        count = check.scalar(
            select(func.count())
            .select_from(RateLimitWindow)
            .where(
                RateLimitWindow.scope == "pilot",
                RateLimitWindow.subject_id == "rl-pilot-user",
            )
        )
    assert count == 1