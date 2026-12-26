import os
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy.engine import make_url

SYNTHETIC_HASH = "scrypt$131072$8$1$" + "a" * 32 + "$" + "b" * 64


@pytest.fixture
def identity_connections():
    raw = os.environ.get("OS_AGENT_POSTGRES_TEST_URL")
    if not raw:
        pytest.skip("private PostgreSQL fixture required")
    url = make_url(raw)
    host = str(url.query.get("host", ""))
    if not host.startswith("/tmp/os-fix-pg-") or url.database != "fix_main":
        pytest.skip("identity concurrency requires the owned os-fix-pg fixture")
    info = {
        "host": host,
        "port": int(url.query["port"]),
        "dbname": url.database,
        "user": url.username,
    }
    user_id, token_a, token_b, code_id = (str(uuid4()) for _ in range(4))
    email = f"{uuid4().hex}@example.invalid"
    digests = [uuid4().hex * 2, uuid4().hex * 2]
    with psycopg.connect(**info, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO users(id,email,password_hash,status,created_at) "
            "VALUES (%s,%s,%s,'active',now())",
            (user_id, email, SYNTHETIC_HASH),
        )
        for token_id, digest in zip((token_a, token_b), digests, strict=True):
            connection.execute(
                "INSERT INTO access_tokens(id,user_id,label,token_digest,status,"
                "expires_at,created_at) "
                "VALUES (%s,%s,'synthetic',%s,'active',now()+interval '1 hour',now())",
                (token_id, user_id, digest),
            )
        connection.execute(
            "INSERT INTO email_verification_codes(id,user_id,email,purpose,code_digest,expires_at,"
            "delivery_status,created_at) VALUES (%s,%s,%s,'password_reset',%s,"
            "now()+interval '15 minutes','sent',now())",
            (code_id, user_id, email, "d" * 64),
        )
    return info, user_id, email, digests


def _wait_for_lock(info, pid):
    with psycopg.connect(**info, autocommit=True) as observer:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            row = observer.execute(
                "SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s", (pid,)
            ).fetchone()
            if row and row[0] == "Lock":
                return
            time.sleep(0.01)
    raise AssertionError("competing request did not reach its serialization lock")


@pytest.mark.parametrize("competing", ["reset", "change", "logout", "withdrawal"])
def test_authenticated_change_serializes_identity_mutations(identity_connections, competing):
    info, user_id, email, digests = identity_connections
    with psycopg.connect(**info) as first, psycopg.connect(**info) as second:
        for connection in (first, second):
            connection.execute("SET statement_timeout='5s'")
            connection.execute("SET deadlock_timeout='100ms'")
            connection.execute("SET LOCAL ROLE os_agent_identity")
        assert first.execute(
            "SELECT * FROM identity_api.authenticate_access_token(%s,true)", (digests[0],)
        ).fetchone()

        def call():
            if competing == "reset":
                result = second.execute(
                    "SELECT * FROM identity_api.reset_password(%s,%s,%s,%s)",
                    (email, "d" * 64, SYNTHETIC_HASH, str(uuid4())),
                ).fetchone()
            else:
                subject = second.execute(
                    "SELECT * FROM identity_api.authenticate_access_token(%s,true)", (digests[1],)
                ).fetchone()
                if subject is None:
                    second.commit()
                    return "token_invalid"
                if competing == "change":
                    result = second.execute(
                        "SELECT * FROM identity_api.change_own_password(%s,%s,%s,%s)",
                        (digests[1], SYNTHETIC_HASH, SYNTHETIC_HASH, str(uuid4())),
                    ).fetchone()
                elif competing == "logout":
                    result = second.execute(
                        "SELECT * FROM identity_api.logout_current(%s,%s)",
                        (digests[1], str(uuid4())),
                    ).fetchone()
                else:
                    result = second.execute(
                        "SELECT * FROM identity_api.revoke_authenticated_subject_tokens(%s,%s,%s)",
                        (digests[1], "withdrawal", str(uuid4())),
                    ).fetchone()
            second.commit()
            return result[0]

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(call)
            _wait_for_lock(info, second.info.backend_pid)
            changed = first.execute(
                "SELECT * FROM identity_api.change_own_password(%s,%s,%s,%s)",
                (digests[0], SYNTHETIC_HASH, SYNTHETIC_HASH, str(uuid4())),
            ).fetchone()
            first.commit()
            assert changed[0] == "ok"
            assert future.result(timeout=7) in {"ok", "token_invalid"}
    with psycopg.connect(**info, autocommit=True) as observer:
        assert (
            observer.execute(
                "SELECT count(*) FROM access_tokens WHERE user_id=%s AND status='active'",
                (user_id,),
            ).fetchone()[0]
            == 0
        )


def test_privacy_role_can_count_but_cannot_read_verification_secrets(identity_connections):
    info, user_id, _, _ = identity_connections
    with psycopg.connect(**info) as connection:
        connection.execute("SET LOCAL ROLE os_agent_privacy")
        assert (
            connection.execute(
                "SELECT count(user_id) FROM email_verification_codes WHERE user_id=%s", (user_id,)
            ).fetchone()[0]
            == 1
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("SELECT email,code_digest FROM email_verification_codes")
