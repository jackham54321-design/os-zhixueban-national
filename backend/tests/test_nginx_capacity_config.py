"""Protect the shared-network limit configuration's security boundaries."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ZONES = ROOT / "infra/nginx/os-agent-rate-limit-http.conf.template"
SERVER = ROOT / "infra/nginx/os-agent-production-server.conf.template"


def _location(source: str, marker: str) -> str:
    assert source.count(marker) == 1
    start = source.index(marker)
    return source[start:source.index("}", start) + 1]


def test_expensive_password_queue_is_post_only_and_skips_session_reads():
    source = ZONES.read_text(encoding="utf-8")
    assert 'map "$request_method:$uri" $os_agent_password_key' in source
    match = re.search(r"^\s*~(\S+)\s+\$server_name;", source, re.MULTILINE)
    assert match
    pattern = re.compile(match.group(1))
    for path in ("login", "register", "password-reset/confirm", "change-password"):
        assert pattern.fullmatch(f"POST:/api/v1/auth/{path}")
        assert not pattern.fullmatch(f"GET:/api/v1/auth/{path}")
        assert not pattern.fullmatch(f"OPTIONS:/api/v1/auth/{path}")
    assert not pattern.fullmatch("GET:/api/v1/auth/session")
    assert not pattern.fullmatch("POST:/api/v1/auth/logout")


def test_auth_and_learning_keep_separate_bounded_ip_and_global_limits():
    source = SERVER.read_text(encoding="utf-8")
    auth = _location(source, "location ^~ /api/v1/auth/ {")
    session = _location(source, "location = /api/v1/auth/session {")
    admin = _location(source, "location ^~ /api/v1/admin/roles/ {")
    learning = _location(source, "location /api/ {")
    assert "limit_req zone=os_agent_auth_edge burst=60 nodelay;" in auth
    assert "limit_req zone=os_agent_password_global burst=120;" in auth
    assert "limit_req zone=os_agent_learning_ip burst=100 delay=20;" in session
    assert "limit_req zone=os_agent_learning_global burst=120 delay=30;" in session
    assert "limit_req zone=os_agent_edge burst=30 nodelay;" in admin
    assert "limit_req zone=os_agent_learning_ip burst=100 delay=20;" in learning
    assert "limit_req zone=os_agent_learning_global burst=120 delay=30;" in learning
    assert all("limit_req_status 429;" in block for block in (auth, session, admin, learning))
