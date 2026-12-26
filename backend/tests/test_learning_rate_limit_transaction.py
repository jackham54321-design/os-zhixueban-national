from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fastapi import Request
from sqlalchemy import func, select

from os_agent_system.core import rate_limit as rate_limit_module
from os_agent_system.modules.identity.models import RateLimitWindow


def _make_request(database: Any) -> Request:
    """构造最小 Request 外壳，提供 Route C 独立事务所需的 app.state。"""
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


def test_enforce_learning_rate_limit_uses_standalone_transaction(
    database: Any,
    monkeypatch: Any,
) -> None:
    """Route C: learning rate-limit upsert must run in a standalone short transaction.

    The counter must not hang on the request-scoped transaction, otherwise the
    SQLite write lock is held from request entry through the whole model call.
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
        rate_limit_module.enforce_learning_rate_limit(
            request,
            request_db,
            SimpleNamespace(user_id="rl-user"),
        )
    finally:
        request_db.close()

    # 核心断言: upsert 使用的不是请求级 session(修复前同一对象 -> 红灯)
    assert captured.get("db") is not None
    assert captured["db"] is not request_db
    assert captured["subject_id"] == "rl-user"
    assert captured["scope"] == "learning"

    # 已提交可见: 独立连接应能看到计数(修复前 upsert 未提交 -> 红灯)
    with database.session_factory() as check:
        count = check.scalar(
            select(func.count())
            .select_from(RateLimitWindow)
            .where(
                RateLimitWindow.scope == "learning",
                RateLimitWindow.subject_id == "rl-user",
            )
        )
    assert count == 1

def test_question_asset_requests_do_not_consume_learning_quota(
    database: Any,
) -> None:
    """题目视觉资产 GET 不得消耗 learning 限流预算。

    打开题面板一次会并行拉取每题 primary+supplemental 资产(数十个请求),
    与交互型学习 API 共享 60/min 窗口时瞬间爆额, 429 把学生后续交互
    (含期末 assemble)全部挡死。资产是幂等只读静态内容, 必须豁免计数。
    """
    from os_agent_system.core.rate_limit import enforce_learning_rate_limit

    app_shell = SimpleNamespace(
        state=SimpleNamespace(
            database=database,
            settings=SimpleNamespace(api_rate_limit_per_minute=60),
        )
    )
    scope = {
        "type": "http",
        "method": "GET",
        "path": (
            "/api/v1/learning/sessions/s1/stage-attempts/a1"
            "/questions/Q-1218/assets/VIS-1218/primary"
        ),
        "raw_path": b"/x",
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
        "app": app_shell,
    }
    request = Request(scope)
    principal = SimpleNamespace(user_id="0" * 36)

    for _ in range(3):
        enforce_learning_rate_limit(request, None, principal)  # type: ignore[arg-type]

    remaining = database.session_factory.begin  # noqa: F841
    with database.session_factory() as probe:
        count = probe.scalar(
            select(func.count()).select_from(RateLimitWindow)
        )
    assert count == 0
