#!/usr/bin/env bash
set -Eeuo pipefail

umask 077

printf 'legacy deployment entry is retired; use the current release runbook\n' >&2
exit 64

if (( EUID != 0 )) || (( $# != 1 )); then
  printf 'usage: run as root: os-agent-deploy-release RELEASE_ROOT\n' >&2
  exit 2
fi

release_root="$(readlink -f "$1")"
application_root=/www/os-agent-system
backend_root="$application_root/backend"
nginx_site=/etc/nginx/conf.d/os-agent-http-bootstrap.conf
nginx_rate=/etc/nginx/conf.d/os-agent-rate-limit-http.conf
service_file=/etc/systemd/system/os-agent-api.service
postgres_secret=/etc/os-agent/credentials/postgres_superuser_password
expected_old_revision=e7b4c9d2a610
expected_new_revision=f0a2c4e6b8d1
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup_root="/var/backups/os-agent/deploy-$stamp"
database_migrated=0
nginx_switched=0

fail_safe() {
  local exit_code=$?
  local observed_revision='unknown'
  trap - ERR
  set +e
  if (( nginx_switched == 1 )) && [[ -f "$backup_root/nginx-site.conf" ]]; then
    /usr/bin/install -m 0644 -o root -g root \
      "$backup_root/nginx-site.conf" "$nginx_site"
    /usr/sbin/nginx -t && /usr/bin/systemctl reload nginx.service
  fi
  observed_revision="$(
    /usr/bin/docker exec -u postgres os-agent-postgres \
      psql -X -A -t -d os_agent -c 'SELECT version_num FROM alembic_version' \
      2>/dev/null
  )"
  if [[ "$observed_revision" != "$expected_old_revision" ]]; then
    database_migrated=1
  fi
  if (( database_migrated == 0 )) && [[ -d "$backup_root/application" ]]; then
    /usr/bin/cp -a "$backup_root/application/." "$application_root/"
  fi
  /usr/bin/systemctl restart os-agent-api.service
  printf 'deployment=failed exit_code=%s backup=%s database_migrated=%s observed_revision=%s\n' \
    "$exit_code" "$backup_root" "$database_migrated" "$observed_revision" >&2
  exit "$exit_code"
}
trap fail_safe ERR

required_files=(
  "$release_root/backend/alembic.ini"
  "$release_root/backend/dist/os_agent_system-0.1.0-py3-none-any.whl"
  "$release_root/backend/migrations/versions/d6a1c4e9b207_qa1_interaction_state.py"
  "$release_root/backend/migrations/versions/e7b4c9d2a610_content_preview_scope.py"
  "$release_root/backend/migrations/versions/f0a2c4e6b8d1_normalize_runtime_content_review_statuses.py"
  "$release_root/infra/nginx/os-agent-production-server.conf.template"
  "$release_root/infra/nginx/os-agent-rate-limit-http.conf.template"
  "$release_root/infra/nginx/os-agent-certbot-deploy-hook"
  "$release_root/infra/postgres/least-privilege.sql"
  "$release_root/infra/postgres/privilege-audit.sql"
  "$release_root/infra/scripts/os-agent-normalize-package-permissions.sh"
  "$release_root/infra/scripts/os-agent-provision-preview.sh"
  "$release_root/infra/scripts/os-agent-quarantine-appledouble.sh"
  "$release_root/infra/systemd/os-agent-api.service"
  "$release_root/web/dist/index.html"
)
for required_file in "${required_files[@]}"; do
  [[ -f "$required_file" && ! -L "$required_file" ]] || {
    printf 'release input is missing or unsafe: %s\n' "$required_file" >&2
    exit 2
  }
done

[[ "$release_root" == /root/os-agent-deploy/*/payload ]] || {
  printf 'release root is outside the root-owned deployment area\n' >&2
  exit 2
}
[[ -d "$application_root" && ! -L "$application_root" ]] || {
  printf 'application root is missing or is a symlink\n' >&2
  exit 2
}
[[ -x "$backend_root/.venv/bin/python" ]] || {
  printf 'existing Python runtime is unavailable\n' >&2
  exit 2
}
[[ -s "$postgres_secret" && ! -L "$postgres_secret" ]] || {
  printf 'PostgreSQL superuser credential is unavailable\n' >&2
  exit 2
}

/usr/sbin/nginx -t
/usr/bin/systemctl is-active --quiet nginx.service
/usr/bin/systemctl is-active --quiet os-agent-postgres.service
/usr/bin/docker inspect os-agent-postgres \
  --format '{{if eq .State.Health.Status "healthy"}}healthy{{else}}unhealthy{{end}}' \
  | /usr/bin/grep -qx healthy

old_revision="$(
  /usr/bin/docker exec -u postgres os-agent-postgres \
    psql -X -A -t -v ON_ERROR_STOP=1 -d os_agent \
    -c 'SELECT version_num FROM alembic_version'
)"
[[ "$old_revision" == "$expected_old_revision" ]] || {
  printf 'unexpected production revision: %s\n' "$old_revision" >&2
  exit 1
}

/usr/bin/install -d -m 0700 -o root -g root \
  "$backup_root" "$backup_root/application"
/usr/bin/cp -a "$application_root/." "$backup_root/application/"
/usr/bin/cp -a "$nginx_site" "$backup_root/nginx-site.conf"
[[ ! -f "$nginx_rate" ]] || /usr/bin/cp -a "$nginx_rate" "$backup_root/nginx-rate.conf"
[[ ! -f "$service_file" ]] || /usr/bin/cp -a "$service_file" "$backup_root/os-agent-api.service"

/usr/bin/docker exec -u postgres os-agent-postgres \
  pg_dump --format=custom --no-owner --no-acl os_agent \
  > "$backup_root/os_agent.pgcustom"
[[ -s "$backup_root/os_agent.pgcustom" ]]
/usr/bin/sha256sum "$backup_root/os_agent.pgcustom" \
  > "$backup_root/os_agent.pgcustom.sha256"

/usr/bin/install -d -m 0755 -o root -g root \
  /var/lib/letsencrypt/.well-known/acme-challenge
if [[ ! -s /etc/letsencrypt/live/os.uplinkwolf.cn/fullchain.pem \
      || ! -s /etc/letsencrypt/live/os.uplinkwolf.cn/privkey.pem ]]; then
  /usr/bin/certbot certonly \
    --webroot --webroot-path /var/lib/letsencrypt \
    --preferred-challenges http \
    --non-interactive --agree-tos --register-unsafely-without-email \
    --cert-name os.uplinkwolf.cn -d os.uplinkwolf.cn
fi
/usr/bin/openssl x509 -checkend 2592000 -noout \
  -in /etc/letsencrypt/live/os.uplinkwolf.cn/fullchain.pem
/usr/bin/openssl x509 -in /etc/letsencrypt/live/os.uplinkwolf.cn/fullchain.pem \
  -noout -ext subjectAltName | /usr/bin/grep -Fq 'DNS:os.uplinkwolf.cn'

/usr/bin/systemctl stop os-agent-api.service
/usr/bin/install -d -m 0755 -o root -g root \
  "$backend_root/migrations" "$backend_root/migrations/versions" \
  "$application_root/infra" "$application_root/web/dist"
/usr/bin/cp -a "$release_root/backend/migrations/." "$backend_root/migrations/"
/usr/bin/install -m 0644 -o root -g root \
  "$release_root/backend/alembic.ini" "$backend_root/alembic.ini"
/usr/bin/install -m 0644 -o root -g root \
  "$release_root/backend/pyproject.toml" "$backend_root/pyproject.toml"
/usr/bin/install -m 0644 -o root -g root \
  "$release_root/backend/requirements.production.lock.txt" \
  "$backend_root/requirements.production.lock.txt"
/usr/bin/cp -a "$release_root/infra/." "$application_root/infra/"
/usr/bin/cp -a "$release_root/web/dist/." "$application_root/web/dist/"
/usr/bin/chown -R root:root \
  "$backend_root/migrations" "$application_root/infra" "$application_root/web/dist"
/usr/bin/bash "$application_root/infra/scripts/os-agent-quarantine-appledouble.sh" \
  "$backend_root/migrations" "$backup_root/appledouble-migrations"

"$backend_root/.venv/bin/python" -m pip install \
  --no-index --no-deps --force-reinstall \
  "$release_root/backend/dist/os_agent_system-0.1.0-py3-none-any.whl"
purelib="$(
  "$backend_root/.venv/bin/python" -c \
    'import sysconfig; print(sysconfig.get_paths()["purelib"])'
)"
/usr/bin/bash "$application_root/infra/scripts/os-agent-normalize-package-permissions.sh" \
  "$purelib/os_agent_system" "$purelib/os_agent_system-0.1.0.dist-info"
"$backend_root/.venv/bin/python" -m pip check

PGPASSWORD="$(/usr/bin/cat "$postgres_secret")"
[[ -n "$PGPASSWORD" ]]
export PGPASSWORD
export OS_AGENT_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/os_agent'
export PYTHONDONTWRITEBYTECODE=1
(
  cd "$backend_root"
  "$backend_root/.venv/bin/alembic" upgrade head
)
unset PGPASSWORD OS_AGENT_DATABASE_URL

new_revision="$(
  /usr/bin/docker exec -u postgres os-agent-postgres \
    psql -X -A -t -v ON_ERROR_STOP=1 -d os_agent \
    -c 'SELECT version_num FROM alembic_version'
)"
[[ "$new_revision" == "$expected_new_revision" ]]
database_migrated=1

/usr/bin/docker exec -i -u postgres os-agent-postgres \
  psql -X -v ON_ERROR_STOP=1 -d os_agent \
  < "$application_root/infra/postgres/least-privilege.sql"
/usr/bin/docker exec -i -u postgres os-agent-postgres \
  psql -X -v ON_ERROR_STOP=1 -d os_agent \
  < "$application_root/infra/postgres/privilege-audit.sql"

/usr/bin/install -m 0644 -o root -g root \
  "$release_root/infra/systemd/os-agent-api.service" "$service_file"
/usr/bin/systemctl daemon-reload
/usr/bin/systemctl start os-agent-api.service
for _ in {1..30}; do
  if /usr/bin/curl --noproxy '*' --fail --silent --show-error \
      --max-time 3 http://127.0.0.1:8010/health/ready >/dev/null; then
    break
  fi
  /usr/bin/sleep 1
done
/usr/bin/curl --noproxy '*' --fail --silent --show-error \
  --max-time 5 http://127.0.0.1:8010/health/live >/dev/null
/usr/bin/curl --noproxy '*' --fail --silent --show-error \
  --max-time 5 http://127.0.0.1:8010/health/ready >/dev/null

/usr/bin/install -m 0644 -o root -g root \
  "$release_root/infra/nginx/os-agent-rate-limit-http.conf.template" "$nginx_rate"
/usr/bin/install -d -m 0755 -o root -g root \
  /etc/letsencrypt/renewal-hooks/deploy
/usr/bin/install -m 0755 -o root -g root \
  "$release_root/infra/nginx/os-agent-certbot-deploy-hook" \
  /etc/letsencrypt/renewal-hooks/deploy/os-agent-nginx

/usr/bin/sed \
  -e 's#__WEB_DIST__#/www/os-agent-system/web/dist#g' \
  -e 's#__TLS_FULLCHAIN__#/etc/letsencrypt/live/os.uplinkwolf.cn/fullchain.pem#g' \
  -e 's#__TLS_PRIVATE_KEY__#/etc/letsencrypt/live/os.uplinkwolf.cn/privkey.pem#g' \
  "$release_root/infra/nginx/os-agent-production-server.conf.template" \
  > "$backup_root/os-agent-production.conf.rendered"
/usr/bin/install -m 0644 -o root -g root \
  "$backup_root/os-agent-production.conf.rendered" "$nginx_site"
nginx_switched=1
if [[ -f /etc/nginx/ssl/uplinkwolf.cn.key ]]; then
  /usr/bin/chown root:root /etc/nginx/ssl/uplinkwolf.cn.key
  /usr/bin/chmod 0600 /etc/nginx/ssl/uplinkwolf.cn.key
fi
/usr/sbin/nginx -t
/usr/bin/systemctl reload nginx.service
/usr/bin/systemctl enable --now certbot-renew.timer

/usr/bin/curl --noproxy '*' --fail --silent --show-error --max-time 8 \
  --resolve os.uplinkwolf.cn:443:127.0.0.1 \
  https://os.uplinkwolf.cn/ >/dev/null
/usr/bin/curl --noproxy '*' --fail --silent --show-error --max-time 8 \
  --resolve os.uplinkwolf.cn:443:127.0.0.1 \
  https://os.uplinkwolf.cn/health/ready >/dev/null
/usr/bin/curl --noproxy '*' --silent --show-error --max-time 8 \
  -o /dev/null -w '%{http_code}' \
  --resolve os.uplinkwolf.cn:80:127.0.0.1 \
  http://os.uplinkwolf.cn/ | /usr/bin/grep -qx 308

certificate_enddate="$(
  /usr/bin/openssl x509 -in /etc/letsencrypt/live/os.uplinkwolf.cn/fullchain.pem \
    -noout -enddate
)"
printf 'deployment=verified backup=%s old_revision=%s new_revision=%s %s\n' \
  "$backup_root" "$old_revision" "$new_revision" "$certificate_enddate"
