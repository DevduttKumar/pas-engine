#!/usr/bin/env bash
#
# fix-ssh.sh — restore SSH on a PAS Pi when port 22 is closed after image clone.
#
# Run ON the Pi with a keyboard+monitor (or serial console), as root:
#
#   sudo bash fix-ssh.sh
#
# Or from a USB stick / after mounting the card on another Linux machine
# (chroot), same commands.
#
set -u

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo bash $0" >&2
  exit 1
fi

echo "[fix-ssh] ensuring host keys..."
if ! ls /etc/ssh/ssh_host_*_key >/dev/null 2>&1; then
  echo "[fix-ssh] no host keys — generating"
  ssh-keygen -A || true
  ssh-keygen -q -N "" -t ed25519 -f /etc/ssh/ssh_host_ed25519_key 2>/dev/null || true
  ssh-keygen -q -N "" -t rsa -b 3072 -f /etc/ssh/ssh_host_rsa_key 2>/dev/null || true
else
  echo "[fix-ssh] host keys present:"
  ls -la /etc/ssh/ssh_host_*_key
fi

# Permit password auth (lab appliances; tighten for production later)
if [[ -f /etc/ssh/sshd_config ]]; then
  sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication yes/' /etc/ssh/sshd_config
  sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
  # Drop-in is cleaner on modern Debian
  mkdir -p /etc/ssh/sshd_config.d
  cat > /etc/ssh/sshd_config.d/99-pas-lab.conf <<'EOF'
PasswordAuthentication yes
PubkeyAuthentication yes
EOF
fi

echo "[fix-ssh] enabling and starting ssh..."
systemctl unmask ssh 2>/dev/null || true
systemctl unmask sshd 2>/dev/null || true
systemctl enable ssh 2>/dev/null || systemctl enable sshd 2>/dev/null || true
systemctl restart ssh 2>/dev/null || systemctl restart sshd 2>/dev/null || true
systemctl start ssh 2>/dev/null || systemctl start sshd 2>/dev/null || true

# Raspberry Pi OS sometimes uses ssh.socket
systemctl enable ssh.socket 2>/dev/null || true
systemctl start ssh.socket 2>/dev/null || true

sleep 1
echo "[fix-ssh] status:"
systemctl is-active ssh 2>/dev/null || systemctl is-active sshd 2>/dev/null || echo "(service name unknown)"
ss -lntp 2>/dev/null | grep -E ':22\s' || netstat -lntp 2>/dev/null | grep ':22' || echo "WARN: nothing listening on :22 yet"

# Clear stuck identity flag so a bad re-run doesn't loop
rm -f /var/lib/pas/needs-firstboot-identity

echo
echo "[fix-ssh] done. From your Mac try:"
echo "  ssh-keygen -R \$(hostname -I | awk '{print \$1}')"
echo "  ssh ads@\$(hostname -I | awk '{print \$1}')"
