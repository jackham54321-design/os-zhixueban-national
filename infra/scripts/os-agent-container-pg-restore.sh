#!/usr/bin/env bash
set -euo pipefail

umask 077

if (( $# != 6 )); then
  printf 'unexpected pg_restore argument count\n' >&2
  exit 2
fi
if [[
  "$1" != "--exit-on-error"
  || "$2" != "--no-owner"
  || "$3" != "--no-acl"
  || "$4" != "--dbname"
]]; then
  printf 'pg_restore invocation is outside the restore contract\n' >&2
  exit 2
fi

target_url="$5"
dump_path="$6"
if [[
  ! "$target_url" =~ ^postgresql://os_agent_restore@127\.0\.0\.1:5432/(os_agent_restore_[a-z0-9_]+)$
]]; then
  printf 'pg_restore target is outside the isolated restore boundary\n' >&2
  exit 2
fi
target_database="${BASH_REMATCH[1]}"

allowed_directory="${OS_AGENT_RESTORE_INPUT_DIRECTORY:?missing restore input directory}"
pgpass_path="${PGPASSFILE:?missing restore pgpass file}"
if (( EUID == 0 )); then
  if [[
    ! "$allowed_directory" =~ ^/var/lib/os-agent-restore/[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$
    || "$pgpass_path" != "/etc/os-agent/credentials/restore_pgpass"
  ]]; then
    printf 'production restore paths are outside the approved boundary\n' >&2
    exit 2
  fi
  docker_bin="/usr/bin/docker"
  production_mode=true
else
  if [[ "${OS_AGENT_CONTAINER_RESTORE_TEST_MODE:-}" != "1" ]]; then
    printf 'container restore helper requires root\n' >&2
    exit 2
  fi
  docker_bin="${OS_AGENT_DOCKER_BIN:?missing test docker executable}"
  production_mode=false
fi

if [[
  ! -d "$allowed_directory"
  || -L "$allowed_directory"
  || ! -f "$dump_path"
  || -L "$dump_path"
  || ! -s "$dump_path"
  || ! -f "$pgpass_path"
  || -L "$pgpass_path"
  || ! -s "$pgpass_path"
  || ! -x "$docker_bin"
]]; then
  printf 'container restore input validation failed\n' >&2
  exit 2
fi

resolved_directory="$(cd "$allowed_directory" && pwd -P)"
dump_directory="$(cd "$(dirname "$dump_path")" && pwd -P)"
if [[
  "$dump_directory" != "$resolved_directory"
  || "$(basename "$dump_path")" != "database.pgcustom"
]]; then
  printf 'container restore dump is outside the input boundary\n' >&2
  exit 2
fi

if stat -f '%u %Lp' "$dump_path" >/dev/null 2>&1; then
  read -r dump_uid dump_mode < <(stat -f '%u %Lp' "$dump_path")
  read -r pgpass_uid pgpass_mode < <(stat -f '%u %Lp' "$pgpass_path")
else
  read -r dump_uid dump_mode < <(stat -c '%u %a' "$dump_path")
  read -r pgpass_uid pgpass_mode < <(stat -c '%u %a' "$pgpass_path")
fi
if [[
  "$dump_uid" != "$EUID"
  || "$dump_mode" != "600"
  || "$pgpass_uid" != "$EUID"
  || "$pgpass_mode" != "600"
]]; then
  printf 'container restore inputs must be owner-only\n' >&2
  exit 2
fi

if ! awk -F: -v database="$target_database" '
  NR == 1 && NF == 5 && $1 == "127.0.0.1" && $2 == "5432" && $3 == database && $4 == "os_agent_restore" && length($5) > 0 {
    valid = 1
    next
  }
  {
    exit 1
  }
  END {
    if (!valid || NR != 1) {
      exit 1
    }
  }
' "$pgpass_path"; then
  printf 'container restore credential binding is invalid\n' >&2
  exit 2
fi

image_ref="pgvector/pgvector:0.8.5-pg17-bookworm@sha256:d2ef61f42ef767baa5a1475393303cc235bcd92febd9d7014eddb48b41f3bad0"
if [[ "$production_mode" == true ]]; then
  expected_image_id="sha256:d2ef61f42ef767baa5a1475393303cc235bcd92febd9d7014eddb48b41f3bad0"
  actual_image_id="$(
    "$docker_bin" inspect os-agent-postgres --format '{{.Image}}'
  )"
  database_health="$(
    "$docker_bin" inspect os-agent-postgres \
      --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}'
  )"
  if [[
    "$actual_image_id" != "$expected_image_id"
    || "$database_health" != "healthy"
  ]]; then
    printf 'production PostgreSQL container identity is invalid\n' >&2
    exit 1
  fi
fi

"$docker_bin" run \
  --rm \
  --pull never \
  --network container:os-agent-postgres \
  --read-only \
  --user 0:0 \
  --cap-drop ALL \
  --security-opt no-new-privileges:true \
  --pids-limit 128 \
  --memory 256m \
  --cpus 0.50 \
  --tmpfs /tmp:rw,noexec,nosuid,size=32m \
  --volume "$resolved_directory:/restore:ro" \
  --volume "$pgpass_path:/run/secrets/pgpass:ro" \
  --env PGPASSFILE=/run/secrets/pgpass \
  --entrypoint pg_restore \
  "$image_ref" \
  --exit-on-error \
  --no-owner \
  --no-acl \
  --no-comments \
  --dbname "$target_url" \
  /restore/database.pgcustom

printf 'container_restore=verified target=%s\n' "$target_database"
