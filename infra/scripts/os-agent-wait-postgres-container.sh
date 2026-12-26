#!/usr/bin/env bash
set -euo pipefail

container_name="${1:-os-agent-postgres}"
timeout_seconds="${2:-120}"

if [[ ! "$timeout_seconds" =~ ^[0-9]+$ ]] || ((timeout_seconds < 1)); then
  printf 'invalid timeout: %s\n' "$timeout_seconds" >&2
  exit 2
fi

deadline=$((SECONDS + timeout_seconds))
while ((SECONDS < deadline)); do
  status="$(
    docker inspect \
      --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' \
      "$container_name" 2>/dev/null || true
  )"
  case "$status" in
    healthy)
      printf 'container=%s health=healthy\n' "$container_name"
      exit 0
      ;;
    unhealthy | exited | dead)
      printf 'container=%s health=%s\n' "$container_name" "$status" >&2
      exit 1
      ;;
  esac
  sleep 2
done

printf 'container=%s health=timeout\n' "$container_name" >&2
exit 1
