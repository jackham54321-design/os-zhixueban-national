from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_maintenance_is_static_accessible_and_does_not_resubmit_answers():
    html = (ROOT / "infra/maintenance/index.html").read_text()
    for fragment in (
        'lang="zh-CN"',
        'name="viewport"',
        "系统维护中",
        "没提交",
        'href="/"',
        ":focus-visible",
        "不会自动刷新",
    ):
        assert fragment in html
    for unsafe in ("<script", "<form", 'http-equiv="refresh"', 'src="http', 'href="http'):
        assert unsafe not in html


def test_maintenance_template_has_no_upstream_or_other_origin():
    config = (ROOT / "infra/nginx/os-agent-maintenance.conf.template").read_text()
    active = "\n".join(line.split("#")[0] for line in config.splitlines())
    assert active.count("server_name os.uplinkwolf.cn;") == 2
    for forbidden in ("proxy_pass", "fastcgi_pass", "uwsgi_pass", "grpc_pass", "include "):
        assert forbidden not in active
    assert active.count("location / { return 503; }") == 2
    assert active.count('Retry-After "300" always') == 2
    assert active.count('Cache-Control "no-store" always') == 2
    assert active.count("internal;") == 2
    assert active.count("alias __MAINTENANCE_ROOT__/index.html;") == 2


@pytest.mark.parametrize("service", ["api", "identity"])
def test_public_services_cannot_inherit_operator_release_configuration(service):
    unit = (ROOT / f"infra/systemd/os-agent-{service}.service").read_text()
    assert "InaccessiblePaths=-/etc/os-agent/os-agent-operator.env -/etc/os-agent/recovery" in unit
    unset = next(line for line in unit.splitlines() if line.startswith("UnsetEnvironment="))
    for name in (
        "RELEASE_DATABASE_URL",
        "RELEASE_PREPARE_DATABASE_URL",
        "CONTENT_APPROVAL_DATABASE_URL",
        "CONTENT_REVIEW_DATABASE_URL",
        "BACKUP_DATABASE_URL",
    ):
        assert "OS_AGENT_" + name in unset
    assert "EnvironmentFile=/etc/os-agent/os-agent.env" in unit
    assert "EnvironmentFile=/etc/os-agent/os-agent-operator.env" not in unit


def test_production_http2_template_supports_ubuntu_2404_nginx():
    config = (ROOT / "infra/nginx/os-agent-production-server.conf.template").read_text()
    active = "\n".join(line.split("#")[0] for line in config.splitlines())
    assert "listen 443 ssl http2;" in active
    assert "listen [::]:443 ssl http2;" in active
    assert "http2 on;" not in active


def test_validation_maintenance_guard_is_fail_closed_and_uses_original_peer():
    config = (ROOT / "infra/nginx/os-agent-maintenance-guard.conf.template").read_text()
    active = "\n".join(line.split("#")[0] for line in config.splitlines())
    assert "set $os_agent_guarded 1;" in active
    assert "if (-f __PUBLIC_OPEN_FLAG__) { set $os_agent_guarded 0; }" in active
    assert "if ($realip_remote_addr = 127.0.0.1)" in active
    assert "if ($realip_remote_addr = ::1)" in active
    assert "if ($os_agent_guarded = 1) { return 503; }" in active
    assert "error_page 503 @os_agent_guard_maintenance;" in active
    assert "location @os_agent_guard_maintenance" in active
    assert "return 503 '__MAINTENANCE_HTML__';" in active
    html = (ROOT / "infra/maintenance/index.html").read_text()
    assert len(html.encode()) < 4096 and not any(char in html for char in ("'", "$", "\\"))
    for unsafe in ("$http_", "$arg_", "$cookie_", "proxy_pass", "error_page 503 /"):
        assert unsafe not in active


def test_target_nginx_verifier_accepts_real_guarded_routes_not_fake_comment_routes(tmp_path):
    from os_agent_system.modules.release.deployment_manifest import _verify_effective_nginx

    config = (ROOT / "infra/nginx/os-agent-production-server.conf.template").read_text()
    guard = (ROOT / "infra/nginx/os-agent-maintenance-guard.conf.template").read_text()
    html = (ROOT / "infra/maintenance/index.html").read_text()
    guard = guard.replace("__PUBLIC_OPEN_FLAG__", "/etc/os-agent/public-open")
    guard = guard.replace("__MAINTENANCE_HTML__", html)
    config = config.replace("    index index.html;", "    index index.html;\n" + guard, 1)
    config = config.replace("__WEB_DIST__", str(tmp_path))
    config = config.replace("__TLS_FULLCHAIN__", "/test/cert.pem")
    config = config.replace("__TLS_PRIVATE_KEY__", "/test/key.pem")
    path = tmp_path / "effective.conf"
    path.write_text(config)
    path.chmod(0o600)
    assert _verify_effective_nginx(path, expected_web_dist=tmp_path)["status"] == "verified"
    path.write_text("\n".join("# " + line for line in config.splitlines()))
    assert _verify_effective_nginx(path, expected_web_dist=tmp_path)["status"] == "blocked"


def test_nginx_comment_stripping_preserves_quoted_hashes_and_escapes():
    from os_agent_system.modules.release.deployment_manifest import _strip_nginx_comments

    source = "# removed\nreturn 503 'color:#18221d'; # removed\nset $x \"a\\\"#literal\";\n"
    result = _strip_nginx_comments(source)
    assert "removed" not in result
    assert "color:#18221d" in result and 'a\\\"#literal' in result
