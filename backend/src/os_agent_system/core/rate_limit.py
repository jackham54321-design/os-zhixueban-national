from __future__ import annotations

import re
from datetime import UTC, datetime

from fastapi import HTTPException, Request, status
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from os_agent_system.core.dependencies import DbSession
from os_agent_system.core.security import CurrentPrincipal, Principal, ShortLivedCurrentPrincipal
from os_agent_system.modules.identity.database_api import IdentityDatabaseApi
from os_agent_system.modules.identity.models import RateLimitWindow

# 形如 /questions/{qid}/assets/{aid}/{variant} 的题目视觉资产端点
_QUESTION_ASSET_PATH_RE = re.compile(r"/questions/[^/]+/assets/[^/]+/[^/]+$")
_PRACTICE_ASSET_PATH_RE = re.compile(r"/exam-408/practice-attempts/[^/]+/assets/[^/]+$")


def _increment_window(
    db: DbSession,
    *,
    subject_id: str,
    scope: str,
    window_started_at: datetime,
) -> int:
    values = {
        "subject_id": subject_id,
        "scope": scope,
        "window_started_at": window_started_at,
        "request_count": 1,
    }
    dialect_name = db.bind.dialect.name if db.bind is not None else ""
    if dialect_name == "postgresql":
        postgresql_statement = postgresql_insert(RateLimitWindow).values(**values)
        postgresql_upsert = postgresql_statement.on_conflict_do_update(
            index_elements=["subject_id", "scope", "window_started_at"],
            set_={"request_count": RateLimitWindow.request_count + 1},
        ).returning(RateLimitWindow.request_count)
        result = db.scalar(postgresql_upsert)
    elif dialect_name == "sqlite":
        sqlite_statement = sqlite_insert(RateLimitWindow).values(**values)
        sqlite_upsert = sqlite_statement.on_conflict_do_update(
            index_elements=["subject_id", "scope", "window_started_at"],
            set_={"request_count": RateLimitWindow.request_count + 1},
        ).returning(RateLimitWindow.request_count)
        result = db.scalar(sqlite_upsert)
    else:
        raise RuntimeError(f"unsupported rate-limit database dialect: {dialect_name}")
    if result is None:
        raise RuntimeError("rate-limit counter did not return a value")
    return int(result)


def enforce_learning_rate_limit(
    request: Request,
    _db: DbSession,
    principal: CurrentPrincipal,
) -> None:
    _enforce_learning_window(request, principal)


def enforce_short_lived_learning_rate_limit(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
) -> None:
    _enforce_learning_window(request, principal)


def _enforce_learning_window(request: Request, principal: Principal) -> None:
    # 题目视觉资产 GET 是幂等只读静态内容, 打开题面板一次会并行拉取每题
    # primary+supplemental 资产(数十个请求); 若计入 learning 窗口会瞬间
    # 耗尽每分钟配额并以 429 挡死学生后续交互(含期末 assemble)。豁免计数,
    # 认证与归属校验仍由路由级依赖保持。
    if request.method == "GET" and (
        _QUESTION_ASSET_PATH_RE.search(request.url.path)
        or _PRACTICE_ASSET_PATH_RE.search(request.url.path)
    ):
        return
    # Route C(最小缩窗): upsert 走独立短事务立即提交, 不挂在请求级事务上。
    # 否则 SQLite 写锁从请求入口持到模型评分结束, 并发提交互相阻塞。
    now = datetime.now(UTC)
    with request.app.state.database.session_factory.begin() as db_session:
        request_count = _increment_window(
            db_session,
            subject_id=principal.user_id,
            scope="learning",
            window_started_at=now.replace(second=0, microsecond=0),
        )
    if request_count > request.app.state.settings.api_rate_limit_per_minute:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "rate_limit_exceeded"},
            headers={"Retry-After": "60"},
        )


def enforce_pilot_rate_limit(
    request: Request,
    _db: DbSession,
    principal: CurrentPrincipal,
) -> None:
    _enforce_pilot_window(request, principal)


def enforce_short_lived_pilot_rate_limit(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
) -> None:
    _enforce_pilot_window(request, principal)


def _enforce_pilot_window(request: Request, principal: Principal) -> None:
    # Route C(最小缩窗): upsert 走独立短事务立即提交, 不挂在请求级事务上。
    # 否则 SQLite 写锁从请求入口持到请求结束, 并发提交互相阻塞。
    now = datetime.now(UTC)
    with request.app.state.database.session_factory.begin() as db_session:
        request_count = _increment_window(
            db_session,
            subject_id=principal.user_id,
            scope="pilot",
            window_started_at=now.replace(second=0, microsecond=0),
        )
    if request_count > request.app.state.settings.api_rate_limit_per_minute:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "rate_limit_exceeded"},
            headers={"Retry-After": "60"},
        )


def enforce_qa_rate_limit(
    request: Request,
    principal: ShortLivedCurrentPrincipal,
) -> None:
    now = datetime.now(UTC)
    with request.app.state.database.session_factory.begin() as db:
        request_count = _increment_window(
            db,
            subject_id=principal.user_id,
            scope="qa",
            window_started_at=now.replace(second=0, microsecond=0),
        )
    if request_count > request.app.state.settings.api_rate_limit_per_minute:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "qa_rate_limited"},
            headers={"Retry-After": "60"},
        )


def _anonymous_subject_id(scope: str, subject_key: str) -> str:
    import hashlib

    return hashlib.blake2b(f"{scope}:{subject_key}".encode(), digest_size=16).hexdigest()


def enforce_anonymous_rate_limit(
    request: Request,
    *,
    subject_key: str,
    scope: str,
    limit_per_minute: int,
) -> None:
    """认证类匿名端点限流(按邮箱/IP 等自定义键), 复用 RateLimitWindow 分钟窗。

    与已认证限流不同, 这里的键不含任何身份信息, 由调用方拼接
    (如 "email:<addr>"/"ip:<host>"), 同样绑定目标、不受 header 伪造影响。
    """
    now = datetime.now(UTC)
    with request.app.state.database.session_factory.begin() as db_session:
        subject_digest = _anonymous_subject_id(scope, subject_key)
        if db_session.bind is not None and db_session.bind.dialect.name == "postgresql":
            allowed, request_count, retry_after = IdentityDatabaseApi(
                db_session
            ).hit_auth_rate_limit(
                subject_digest=subject_digest,
                scope=scope,
                limit_per_minute=limit_per_minute,
            )
        else:
            request_count = _increment_window(
                db_session,
                # subject_id 列为 varchar(36)(按用户 UUID 设计), 匿名键含邮箱/IP
                # 可能超长, 定长 128-bit 哈希入库避免 DataError且不丢失区分度。
                subject_id=subject_digest,
                scope=scope,
                window_started_at=now.replace(second=0, microsecond=0),
            )
            allowed = request_count <= limit_per_minute
            retry_after = 60
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "rate_limit_exceeded"},
            headers={"Retry-After": str(retry_after)},
        )
