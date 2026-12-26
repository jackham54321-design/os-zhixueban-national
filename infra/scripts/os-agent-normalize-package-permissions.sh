#!/usr/bin/env bash
set -euo pipefail

PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH

if (( $# != 2 )); then
  printf 'usage: os-agent-normalize-package-permissions PACKAGE_ROOT DIST_INFO_ROOT\n' >&2
  exit 2
fi

roots=()
for input_path in "$@"; do
  [[ -d "$input_path" && ! -L "$input_path" ]] || {
    printf 'package permission target must be a real directory\n' >&2
    exit 2
  }
  root="$(cd "$input_path" && pwd -P)"
  if [[ -n "$(/usr/bin/find "$root" -type l -print -quit)" ]]; then
    printf 'package permission target contains a symlink\n' >&2
    exit 2
  fi
  roots+=("$root")
done

case "${roots[0]}/" in
  "${roots[1]}/"*)
    printf 'package permission targets must not overlap\n' >&2
    exit 2
    ;;
esac
case "${roots[1]}/" in
  "${roots[0]}/"*)
    printf 'package permission targets must not overlap\n' >&2
    exit 2
    ;;
esac

directories=0
files=0
for root in "${roots[@]}"; do
  while IFS= read -r -d '' directory; do
    /bin/chmod 0755 "$directory"
    ((directories += 1))
  done < <(/usr/bin/find "$root" -type d -print0)
  while IFS= read -r -d '' file; do
    /bin/chmod 0644 "$file"
    ((files += 1))
  done < <(/usr/bin/find "$root" -type f -print0)
done

printf 'package_permissions=normalized directories=%s files=%s\n' \
  "$directories" "$files"
