#!/usr/bin/env bash
set -euo pipefail

umask 077

if (( $# != 2 )); then
  printf 'usage: os-agent-container-pg-dump RUNTIME_DIRECTORY PGPASS_FILE\n' >&2
  exit 2
fi

runtime_directory="$1"
pgpass_path="$2"
if (( EUID == 0 )); then
  if [[
    "$runtime_directory" != "/run/os-agent-backup"
    || "$pgpass_path" != "/run/credentials/os-agent-backup.service/pgpass"
  ]]; then
    printf 'production dump paths are not bound to the service runtime\n' >&2
    exit 2
  fi
  docker_bin="/usr/bin/docker"
  production_mode=true
else
  if [[ "${OS_AGENT_CONTAINER_DUMP_TEST_MODE:-}" != "1" ]]; then
    printf 'container dump helper requires root\n' >&2
    exit 2
  fi
  docker_bin="${OS_AGENT_DOCKER_BIN:?missing test docker executable}"
  production_mode=false
fi

if [[
  ! -d "$runtime_directory"
  || -L "$runtime_directory"
  || ! -f "$pgpass_path"
  || -L "$pgpass_path"
  || ! -s "$pgpass_path"
  || ! -x "$docker_bin"
]]; then
  printf 'container dump input validation failed\n' >&2
  exit 2
fi

if stat -f '%u %g' "$runtime_directory" >/dev/null 2>&1; then
  read -r runtime_uid runtime_gid < <(stat -f '%u %g' "$runtime_directory")
else
  read -r runtime_uid runtime_gid < <(stat -c '%u %g' "$runtime_directory")
fi
if [[ ! "$runtime_uid" =~ ^[0-9]+$ || ! "$runtime_gid" =~ ^[0-9]+$ ]]; then
  printf 'container dump runtime ownership is invalid\n' >&2
  exit 2
fi

container_pgpass="$runtime_directory/container.pgpass"
output_path="$runtime_directory/precreated.pgcustom"
docker_config="$runtime_directory/docker-cli"
if [[ -e "$container_pgpass" || -e "$output_path" ]]; then
  printf 'container dump output path already exists\n' >&2
  exit 2
fi

/usr/bin/install -m 0600 /dev/null "$container_pgpass"
/usr/bin/install -d -m 0700 "$docker_config"
export DOCKER_CONFIG="$docker_config"
awk -F: '
  BEGIN { OFS = ":" }
  NF == 5 {
    $1 = "database"
    print
    valid = 1
  }
  END {
    if (!valid) {
      exit 1
    }
  }
' "$pgpass_path" > "$container_pgpass"
chmod 0600 "$container_pgpass"
if [[ -x /usr/bin/chown ]]; then
  chown_bin=/usr/bin/chown
elif [[ -x /bin/chown ]]; then
  chown_bin=/bin/chown
elif [[ -x /usr/sbin/chown ]]; then
  chown_bin=/usr/sbin/chown
else
  printf 'container dump requires chown\n' >&2
  exit 2
fi
"$chown_bin" "$runtime_uid:$runtime_gid" "$container_pgpass"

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
  network_binding="$(
    "$docker_bin" inspect os-agent-postgres \
      --format '{{if index .NetworkSettings.Networks "os-agent-production_default"}}bound{{end}}'
  )"
  if [[
    "$actual_image_id" != "$expected_image_id"
    || "$database_health" != "healthy"
    || "$network_binding" != "bound"
  ]]; then
    printf 'production PostgreSQL container identity is invalid\n' >&2
    exit 1
  fi
fi

"$docker_bin" run \
  --rm \
  --pull never \
  --network os-agent-production_default \
  --read-only \
  --user "$runtime_uid:$runtime_gid" \
  --cap-drop ALL \
  --security-opt no-new-privileges:true \
  --pids-limit 128 \
  --memory 256m \
  --cpus 0.50 \
  --tmpfs /tmp:rw,noexec,nosuid,size=32m \
  --volume "$runtime_directory:/backup:rw" \
  --env PGPASSFILE=/backup/container.pgpass \
  --entrypoint pg_dump \
  "$image_ref" \
  --format=custom \
  --no-owner \
  --no-acl \
  --file=/backup/precreated.pgcustom \
  postgresql://os_agent_backup@database:5432/os_agent

if [[ ! -f "$output_path" || -L "$output_path" || ! -s "$output_path" ]]; then
  printf 'container pg_dump did not produce a bounded regular file\n' >&2
  exit 1
fi
chmod 0600 "$output_path"
if [[ "$production_mode" == true ]]; then
  /usr/bin/chown --reference="$runtime_directory" "$output_path"
fi

dump_size="$(wc -c < "$output_path" | tr -d ' ')"
printf 'container_dump=verified size_bytes=%s\n' "$dump_size"
