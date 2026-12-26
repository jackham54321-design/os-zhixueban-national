#!/usr/bin/env bash
set -euo pipefail

umask 077

if (( EUID != 0 )); then
  printf 'preview provisioning requires root\n' >&2
  exit 2
fi
if (( $# != 3 )); then
  printf 'usage: os-agent-provision-preview CONTENT_VERSION_ID TOKEN_LABEL CREDENTIAL_OUTPUT\n' >&2
  exit 2
fi

content_version_id="$1"
token_label="$2"
credential_output="$3"
operator_env="/etc/os-agent/os-agent-operator.env"
provision_pgpass="/etc/os-agent/credentials/provision_pgpass"
auth_pepper="/etc/os-agent/credentials/auth_token_pepper"
admin_cli="/www/os-agent-system/backend/.venv/bin/os-agent-admin"

if [[ ! "$content_version_id" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]]; then
  printf 'content version id must be a canonical lowercase UUID\n' >&2
  exit 2
fi
if [[ -z "$token_label" || ${#token_label} -gt 120 ]]; then
  printf 'token label must contain 1 to 120 characters\n' >&2
  exit 2
fi
case "$credential_output" in
  /root/os-agent-credentials/*.json) ;;
  *)
    printf 'credential output must be a JSON file under /root/os-agent-credentials\n' >&2
    exit 2
    ;;
esac
for protected_file in "$operator_env" "$provision_pgpass" "$auth_pepper"; do
  if [[ ! -f "$protected_file" || -L "$protected_file" ]]; then
    printf 'required protected file is missing or unsafe: %s\n' "$protected_file" >&2
    exit 2
  fi
  read -r protected_uid protected_mode < <(stat -c '%u %a' "$protected_file")
  if (( protected_uid != 0 || (8#$protected_mode & 077) != 0 )); then
    printf 'protected file owner or mode is unsafe: %s\n' "$protected_file" >&2
    exit 2
  fi
done
if [[ ! -x "$admin_cli" ]]; then
  printf 'installed admin CLI is unavailable\n' >&2
  exit 2
fi

set -a
# shellcheck disable=SC1090
. "$operator_env"
set +a
export PGPASSFILE="$provision_pgpass"
export OS_AGENT_AUTH_TOKEN_PEPPER_FILE="$auth_pepper"

exec "$admin_cli" provision-preview \
  --course-code OS-PILOT \
  --course-title '操作系统课程智能体试用' \
  --cohort-code owner-preview \
  --content-version-id "$content_version_id" \
  --token-label "$token_label" \
  --expires-days 14 \
  --credential-output "$credential_output"
