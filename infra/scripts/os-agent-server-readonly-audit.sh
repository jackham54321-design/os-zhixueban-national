#!/usr/bin/env bash
set -euo pipefail

export LANG=C
export LC_ALL=C

section() {
  printf '\n[%s]\n' "$1"
}

run_if_available() {
  local command_name="$1"
  shift
  if command -v "$command_name" >/dev/null 2>&1; then
    "$@"
  else
    printf 'unavailable: %s\n' "$command_name"
  fi
}

section identity
date --iso-8601=seconds
hostname
uname -a
sed -n '1,24p' /etc/os-release

section capacity
df -hT /
df -i /
free -m
uptime

section listeners
run_if_available ss ss -lntpH

section firewall
firewall_inspector_found=false
if command -v firewall-cmd >/dev/null 2>&1; then
  firewall_inspector_found=true
  firewall-cmd --state || true
  firewall-cmd --list-all || true
fi
if command -v nft >/dev/null 2>&1; then
  firewall_inspector_found=true
  nft list ruleset | sed -n '1,240p'
fi
if [[ "$firewall_inspector_found" == false ]]; then
  printf 'no supported firewall inspection command found\n'
fi

section ssh_effective_policy
if command -v sshd >/dev/null 2>&1; then
  sshd -t
  audit_host="$(hostname -f 2>/dev/null || hostname)"
  audit_addr="${OS_AGENT_AUDIT_SSH_SOURCE_ADDR:-127.0.0.1}"
  if [[ ! "$audit_addr" =~ ^[0-9A-Fa-f:.]+$ ]]; then
    printf 'invalid OS_AGENT_AUDIT_SSH_SOURCE_ADDR\n' >&2
    exit 2
  fi
  for audit_user in root osops; do
    printf 'context=user=%s,host=%s,addr=%s\n' \
      "$audit_user" "$audit_host" "$audit_addr"
    sshd -T -C "user=$audit_user,host=$audit_host,addr=$audit_addr" |
      awk '$1 ~ /^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication|maxauthtries|allowusers|allowgroups|allowtcpforwarding|x11forwarding|permitopen|permitemptypasswords)$/'
  done
else
  printf 'unavailable: sshd\n'
fi

section privileged_key_fingerprints
if command -v ssh-keygen >/dev/null 2>&1; then
  while IFS= read -r key_file; do
    printf 'file=%s\n' "$key_file"
    stat -c 'mode=%a owner=%U group=%G' "$key_file" 2>/dev/null || true
    awk '!/^[[:space:]]*#/ && NF >= 2 { print $1, $2 }' "$key_file" |
      ssh-keygen -lf - || true
  done < <(
    find /root/.ssh /home \
      -xdev -type f -name authorized_keys -print 2>/dev/null |
      sort
  )
else
  printf 'unavailable: ssh-keygen\n'
fi

section interactive_accounts
getent passwd |
  awk -F: '($3 == 0 || $3 >= 1000) && $7 !~ /(nologin|false)$/ {print $1 ":" $3 ":" $6 ":" $7}'

section core_services
for unit in nginx sshd mariadb docker bt os-agent-postgres os-agent-api; do
  printf '%s=' "$unit"
  systemctl is-active "$unit" 2>/dev/null || true
done

section cloud_and_security_agents
systemctl list-units --type=service --all --no-pager |
  awk 'tolower($0) ~ /(tat|qcloud|barad|yunjing|security|host.*agent)/'

section nginx_validation
if command -v nginx >/dev/null 2>&1; then
  nginx -t
  nginx -V 2>&1 | sed -n '1,3p'
  nginx -T 2>/dev/null |
    awk '$1 ~ /^(server_name|ssl_certificate|ssl_certificate_key)$/ {print}'
else
  printf 'unavailable: nginx\n'
fi

section certificate_inventory
while IFS= read -r certificate; do
  printf 'certificate=%s\n' "$certificate"
  openssl x509 -in "$certificate" -noout \
    -subject -issuer -dates -fingerprint -sha256 || true
done < <(
  find -L /etc/letsencrypt/live /www/server/panel/vhost/cert \
    -maxdepth 4 -type f \
    \( -name fullchain.pem -o -name '*.pem' \) \
    -print 2>/dev/null |
    sort -u
)

section certificate_timers
systemctl list-timers --all --no-pager |
  awk 'tolower($0) ~ /(certbot|acme|ssl|certificate)/'

section package_versions
if command -v rpm >/dev/null 2>&1; then
  rpm -q nginx openssh-server postgresql-server certbot 2>&1 || true
elif command -v dpkg-query >/dev/null 2>&1; then
  dpkg-query -W nginx openssh-server postgresql certbot 2>&1 || true
fi

section recent_access_metadata
last -Fai | sed -n '1,30p'
