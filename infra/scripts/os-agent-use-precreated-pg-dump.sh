#!/usr/bin/env bash
set -euo pipefail

umask 077

expected_database_url="postgresql://os_agent_backup@127.0.0.1:5432/os_agent"
source_path="${OS_AGENT_PRECREATED_DUMP_SOURCE:?missing precreated dump source}"
allowed_directory="${OS_AGENT_PRECREATED_DUMP_DIRECTORY:?missing dump directory}"

if (( $# != 6 )); then
  printf 'unexpected pg_dump argument count\n' >&2
  exit 2
fi
if [[
  "$1" != "--format=custom"
  || "$2" != "--no-owner"
  || "$3" != "--no-acl"
  || "$4" != "--file"
  || "$6" != "$expected_database_url"
]]; then
  printf 'pg_dump invocation is outside the production contract\n' >&2
  exit 2
fi

output_path="$5"
if [[
  ! -d "$allowed_directory"
  || ! -f "$source_path"
  || -L "$source_path"
  || ! -s "$source_path"
  || -e "$output_path"
]]; then
  printf 'precreated dump boundary validation failed\n' >&2
  exit 2
fi

resolved_directory="$(cd "$allowed_directory" && pwd -P)"
source_directory="$(cd "$(dirname "$source_path")" && pwd -P)"
output_directory="$(cd "$(dirname "$output_path")" && pwd -P)"
output_name="$(basename "$output_path")"
if [[
  "$source_directory" != "$resolved_directory"
  || "$output_directory" != "$resolved_directory"
  || "$(basename "$source_path")" != "precreated.pgcustom"
  || ! "$output_name" =~ ^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.pgcustom$
]]; then
  printf 'precreated dump path is outside the runtime boundary\n' >&2
  exit 2
fi

if stat -f '%u %Lp' "$source_path" >/dev/null 2>&1; then
  read -r source_uid source_mode < <(stat -f '%u %Lp' "$source_path")
else
  read -r source_uid source_mode < <(stat -c '%u %a' "$source_path")
fi
if [[ "$source_uid" != "$(id -u)" || "$source_mode" != "600" ]]; then
  printf 'precreated dump must be owner-only\n' >&2
  exit 2
fi

/usr/bin/install -m 0600 "$source_path" "$output_path"
if ! cmp -s "$source_path" "$output_path"; then
  printf 'precreated dump copy verification failed\n' >&2
  exit 1
fi

printf 'precreated_dump=verified\n'
