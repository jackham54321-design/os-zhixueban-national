"""Password hashing and login-session helpers for public account auth.

Uses only the Python standard library (hashlib.scrypt) — no new third-party
dependencies. Email verification codes are stored as digests (never plaintext).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, timedelta
from threading import BoundedSemaphore

from sqlalchemy import select
from sqlalchemy import update as sqlalchemy_update
from sqlalchemy.orm import Session

from os_agent_system.core.security import digest_access_token
from os_agent_system.core.types import utc_now
from os_agent_system.modules.content.models import User
from os_agent_system.modules.identity.models import (
    AccessToken,
    EmailVerificationCode,
)

_SCRYPT_N = 2**17
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_MAXMEM = 256 * 1024 * 1024
# One password operation can allocate about 128 MiB. Bound memory even if
# several source IPs or a slow machine defeat edge-level request pacing.
_SCRYPT_SLOTS = BoundedSemaphore(2)
SCRYPT_SALT_BYTES = 16
SCRYPT_HASH_BYTES = 32

CODE_ALPHABET = "0123456789"
CODE_LENGTH = 6


def hash_password(password: str) -> str:
    if not password or len(password) > 512:
        raise ValueError("password must be 1-512 characters")
    salt = secrets.token_bytes(SCRYPT_SALT_BYTES)
    with _SCRYPT_SLOTS:
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=SCRYPT_HASH_BYTES,
            maxmem=_SCRYPT_MAXMEM,
        )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        params = encoded.split("$")
        if len(params) != 6 or params[0] != "scrypt":
            return False
        n, r, p = int(params[1]), int(params[2]), int(params[3])
        # 拒绝库内被篡改的超界成本参数(防内存/时延放大攻击), 范围对齐 OWASP 建议。
        if not (2**10 <= n <= 2**21 and 8 <= r <= 16 and p == 1):
            return False
        salt = bytes.fromhex(params[4])
        expected = bytes.fromhex(params[5])
        with _SCRYPT_SLOTS:
            derived = hashlib.scrypt(
                password.encode("utf-8"),
                salt=salt,
                n=n,
                r=r,
                p=p,
                dklen=len(expected),
                maxmem=_SCRYPT_MAXMEM,
            )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(derived, expected)


_DUMMY_PASSWORD_HASH: str | None = None


def perform_equivalent_password_work() -> None:
    """Login 在用户不存在时执行等价 scrypt 计算, 抹平"邮箱是否存在"的时延侧信道。"""
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("timing-equalization-dummy")
    verify_password("timing-equalization-dummy", _DUMMY_PASSWORD_HASH)


def new_verification_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def digest_verification_code(email: str, code: str, *, pepper: str) -> str:
    if not pepper:
        raise ValueError("verification code pepper is required")
    return hmac.new(
        pepper.encode("utf-8"),
        f"verification-code-v1\0{email}\0{code}".encode(),
        hashlib.sha256,
    ).hexdigest()


def emit_registration_code(
    db: Session,
    *,
    email: str,
    ttl_minutes: int,
    code_pepper: str,
) -> tuple[str, EmailVerificationCode]:
    """Create a new verification code row, returning (code, row)."""
    code = new_verification_code()
    row = EmailVerificationCode(
        email=email,
        purpose="register",
        code_digest=digest_verification_code(
            email,
            code,
            pepper=code_pepper,
        ),
        expires_at=(utc_now() + timedelta(minutes=ttl_minutes)).astimezone(UTC),
    )
    db.add(row)
    db.flush()
    return code, row


def invalidate_pending_verification_codes(
    db: Session,
    *,
    email: str,
    purpose: str,
) -> None:
    """Resend/重发前作废同邮箱同用途的全部未用码, 缩小暴破窗口。"""
    db.execute(
        sqlalchemy_update(EmailVerificationCode)
        .where(
            EmailVerificationCode.email == email,
            EmailVerificationCode.purpose == purpose,
            EmailVerificationCode.used_at.is_(None),
        )
        .values(used_at=utc_now())
    )
    db.flush()


def consume_verification_code(
    db: Session,
    *,
    email: str,
    purpose: str,
    code: str,
    code_pepper: str,
) -> bool:
    now = utc_now()
    row = db.scalar(
        select(EmailVerificationCode)
        .where(EmailVerificationCode.email == email)
        .where(EmailVerificationCode.purpose == purpose)
        .where(EmailVerificationCode.used_at.is_(None))
        .order_by(EmailVerificationCode.created_at.desc())
    )
    if row is None:
        return False
    expiry = row.expires_at
    if expiry is not None and expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    if expiry is None or expiry <= now:
        return False
    if not hmac.compare_digest(
        row.code_digest,
        digest_verification_code(email, code, pepper=code_pepper),
    ):
        return False
    # 条件更新保证一次性消费原子性: 并发请求只有一个能把 used_at 置上。
    claimed = db.execute(
        sqlalchemy_update(EmailVerificationCode)
        .where(
            EmailVerificationCode.id == row.id,
            EmailVerificationCode.used_at.is_(None),
        )
        .values(used_at=now)
    )
    db.flush()
    rowcount = getattr(claimed, "rowcount", 0)
    return int(rowcount) == 1


def email_is_registered(db: Session, email: str) -> bool:
    return db.scalar(select(User.id).where(User.email == email)) is not None


def issue_login_access_token(
    db: Session,
    *,
    user_id: str,
    ttl_hours: int,
    token_pepper: str,
    label: str,
) -> tuple[AccessToken, str]:
    plaintext = f"osa_{secrets.token_urlsafe(32)}"
    token = AccessToken(
        user_id=user_id,
        label=label,
        token_digest=digest_access_token(plaintext, token_pepper),
        status="active",
        expires_at=(utc_now() + timedelta(hours=ttl_hours)).astimezone(UTC),
    )
    db.add(token)
    db.flush()
    return token, plaintext
