#!/usr/bin/env bash
set -euo pipefail

umask 077
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH

if (( $# != 2 )); then
  printf 'usage: os-agent-quarantine-appledouble SOURCE_ROOT QUARANTINE_ROOT\n' >&2
  exit 2
fi

source_input="$1"
quarantine_input="$2"
[[ -d "$source_input" && ! -L "$source_input" ]] || {
  printf 'AppleDouble source must be a real directory\n' >&2
  exit 2
}
[[ ! -L "$quarantine_input" ]] || {
  printf 'AppleDouble quarantine must not be a symlink\n' >&2
  exit 2
}

source_root="$(cd "$source_input" && pwd -P)"
/usr/bin/install -d -m 0700 "$quarantine_input"
quarantine_root="$(cd "$quarantine_input" && pwd -P)"
case "$quarantine_root/" in
  "$source_root/"*)
    printf 'AppleDouble quarantine must be outside the source tree\n' >&2
    exit 2
    ;;
esac

if /usr/bin/stat -f '%d' "$source_root" >/dev/null 2>&1; then
  source_device="$(/usr/bin/stat -f '%d' "$source_root")"
  quarantine_device="$(/usr/bin/stat -f '%d' "$quarantine_root")"
else
  source_device="$(/usr/bin/stat -c '%d' "$source_root")"
  quarantine_device="$(/usr/bin/stat -c '%d' "$quarantine_root")"
fi
[[ "$source_device" == "$quarantine_device" ]] || {
  printf 'AppleDouble quarantine must be on the source filesystem\n' >&2
  exit 2
}

quarantined=0
while IFS= read -r -d '' source_file; do
  relative_path="${source_file#"$source_root"/}"
  destination="$quarantine_root/$relative_path"
  [[ ! -e "$destination" && ! -L "$destination" ]] || {
    printf 'AppleDouble quarantine destination already exists\n' >&2
    exit 2
  }
  /usr/bin/install -d -m 0700 "$(/usr/bin/dirname "$destination")"
  /bin/mv -- "$source_file" "$destination"
  ((quarantined += 1))
done < <(
  /usr/bin/find "$source_root" -type f -name '._*.py' -print0
)

printf 'appledouble_quarantined=%s\n' "$quarantined"
