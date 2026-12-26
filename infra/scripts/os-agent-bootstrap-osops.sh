#!/usr/bin/env bash
set -euo pipefail

export LANG=C
export LC_ALL=C

if [[ "$(id -u)" -ne 0 ]]; then
  printf 'must run as root\n' >&2
  exit 2
fi

: "${OSOPS_AUTHORIZED_KEY:?OSOPS_AUTHORIZED_KEY is required}"
if [[
  "$OSOPS_AUTHORIZED_KEY" == *$'\n'*
  || ! "$OSOPS_AUTHORIZED_KEY" =~ ^ssh-ed25519[[:space:]][A-Za-z0-9+/=]+[[:space:]][A-Za-z0-9@._:-]+$
]]; then
  printf 'invalid osops authorized key\n' >&2
  exit 2
fi

if id osops >/dev/null 2>&1; then
  osops_home="$(getent passwd osops | awk -F: '{print $6}')"
  osops_shell="$(getent passwd osops | awk -F: '{print $7}')"
  if [[ "$osops_home" != "/home/osops" || "$osops_shell" != "/bin/bash" ]]; then
    printf 'existing osops account has unexpected attributes\n' >&2
    exit 2
  fi
else
  useradd --create-home --home-dir /home/osops --shell /bin/bash osops
fi

install -d -o osops -g osops -m 0700 /home/osops/.ssh
printf '%s\n' "$OSOPS_AUTHORIZED_KEY" |
  install -o osops -g osops -m 0600 /dev/stdin \
    /home/osops/.ssh/authorized_keys

nginx_path="$(command -v nginx)"
if [[ "$nginx_path" != /* ]]; then
  printf 'nginx executable path is unavailable\n' >&2
  exit 2
fi

printf '%s\n' \
  'Defaults:osops !requiretty' \
  "osops ALL=(root) NOPASSWD: /usr/bin/systemctl status nginx, /usr/bin/systemctl status sshd, ${nginx_path} -t" |
  install -o root -g root -m 0440 /dev/stdin \
    /etc/sudoers.d/osops-os-agent

visudo -cf /etc/sudoers.d/osops-os-agent >/dev/null
runuser -u osops -- sudo -n /usr/bin/systemctl status nginx >/dev/null
runuser -u osops -- sudo -n "$nginx_path" -t >/dev/null 2>&1

printf 'account='
getent passwd osops |
  awk -F: '{print $1 ":" $3 ":" $4 ":" $6 ":" $7}'
printf 'home_mode='
stat -c '%a %U:%G' /home/osops
printf 'ssh_mode='
stat -c '%a %U:%G' /home/osops/.ssh
printf 'authorized_keys_mode='
stat -c '%a %U:%G' /home/osops/.ssh/authorized_keys
printf 'authorized_key_fingerprint='
ssh-keygen -lf /home/osops/.ssh/authorized_keys |
  awk '{print $2 " " $4}'
printf 'minimal_sudo=verified\n'
