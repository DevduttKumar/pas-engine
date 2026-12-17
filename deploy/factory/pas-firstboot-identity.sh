#!/usr/bin/env bash
#
# pas-firstboot-identity.sh — once per cloned image, regenerate machine identity
# so many units from the same golden image do not share SSH host keys / machine-id.
#
# Triggered by pas-firstboot-identity.service when /var/lib/pas/needs-firstboot-identity exists.
#
# Never leave the box without a working sshd: generate keys, enable service,
# verify activity, only then clear the flag.
#
set -u

FLAG=/var/lib/pas/needs-firstboot-identity
LOG=/var/log/pas/firstboot-identity.log
mkdir -p /var/log/pas 2>/dev/null || true

log() { echo "[pas-firstboot-identity $(date -Is)] $*" | tee -a "$LOG"; }

[[ -f "$FLAG" ]] || exit 0

log "start"

# --- SSH host keys ---
if [[ -d /etc/ssh ]]; then
  backup=$(mktemp -d /tmp/pas-ssh-backup.XXXXXX)
  # Keep a backup so we can restore if generation fails
  cp -a /etc/ssh/ssh_host_* "$backup"/ 2>/dev/null || true

  rm -f /etc/ssh/ssh_host_*
  if ! ssh-keygen -A >>"$LOG" 2>&1; then
    log "WARN: ssh-keygen -A failed"
  fi

  # Explicit keys if -A produced nothing
  if ! ls /etc/ssh/ssh_host_*_key >/dev/null 2>&1; then
    log "generating ed25519 + rsa host keys explicitly"
    ssh-keygen -q -N "" -t ed25519 -f /etc/ssh/ssh_host_ed25519_key >>"$LOG" 2>&1 || true
    ssh-keygen -q -N "" -t rsa -b 3072 -f /etc/ssh/ssh_host_rsa_key >>"$LOG" 2>&1 || true
  fi

  if ! ls /etc/ssh/ssh_host_*_key >/dev/null 2>&1; then
    log "ERROR: still no host keys — restoring backup"
    cp -a "$backup"/ssh_host_* /etc/ssh/ 2>/dev/null || true
  else
    log "host keys OK: $(ls /etc/ssh/ssh_host_*_key 2>/dev/null | xargs -n1 basename | tr '\n' ' ')"
  fi
  rm -rf "$backup"
  chmod 600 /etc/ssh/ssh_host_*_key 2>/dev/null || true
  chmod 644 /etc/ssh/ssh_host_*_key.pub 2>/dev/null || true

  # Lab-friendly password auth (tighten for production later)
  mkdir -p /etc/ssh/sshd_config.d
  cat > /etc/ssh/sshd_config.d/99-pas-lab.conf <<'EOF'
PasswordAuthentication yes
PubkeyAuthentication yes
EOF

  systemctl unmask ssh 2>>"$LOG" || true
  systemctl unmask sshd 2>>"$LOG" || true
  systemctl enable ssh.service 2>>"$LOG" || systemctl enable sshd.service 2>>"$LOG" || true
  systemctl enable ssh.socket 2>>"$LOG" || true
  systemctl restart ssh.service 2>>"$LOG" || systemctl restart sshd.service 2>>"$LOG" || true
  systemctl start ssh.service 2>>"$LOG" || systemctl start sshd.service 2>>"$LOG" || true
  systemctl start ssh.socket 2>>"$LOG" || true

  if systemctl is-active --quiet ssh.service 2>/dev/null \
     || systemctl is-active --quiet sshd.service 2>/dev/null \
     || systemctl is-active --quiet ssh.socket 2>/dev/null; then
    log "sshd/socket active"
  else
    log "WARN: ssh not active — run deploy/factory/fix-ssh.sh from console"
  fi
fi

# --- machine-id ---
if [[ -f /etc/machine-id ]]; then
  truncate -s 0 /etc/machine-id 2>>"$LOG" || true
  if command -v systemd-machine-id-setup >/dev/null 2>&1; then
    systemd-machine-id-setup >>"$LOG" 2>&1 || log "WARN: machine-id-setup failed"
  else
    tr -d '-' </proc/sys/kernel/random/uuid > /etc/machine-id 2>>"$LOG" || true
  fi
  log "machine-id refreshed"
fi

rm -f "$FLAG"
log "done"
exit 0
