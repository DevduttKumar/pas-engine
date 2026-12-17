#!/usr/bin/env bash
#
# install-pas-boot.sh — one-shot installer for Phase 2 boot reliability.
# Run ON the Pi as a user with passwordless or interactive sudo, from the repo:
#
#   cd ~/pas-engine
#   sudo bash deploy/install-pas-boot.sh
#
# Optional env:
#   PAS_ROOT=/home/ads/pas-engine
#   PAS_USER=ads
#
set -euo pipefail

PAS_ROOT="${PAS_ROOT:-/home/ads/pas-engine}"
PAS_USER="${PAS_USER:-ads}"
SCRIPT_SRC="${PAS_ROOT}/deploy/pas-boot.sh"
UNIT_SRC="${PAS_ROOT}/deploy/pas-boot.service"
SCRIPT_DST=/usr/local/sbin/pas-boot.sh
UNIT_DST=/etc/systemd/system/pas-boot.service

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo bash deploy/install-pas-boot.sh" >&2
  exit 1
fi

if [[ ! -f "$SCRIPT_SRC" ]]; then
  echo "Missing $SCRIPT_SRC — set PAS_ROOT or run from the correct clone" >&2
  exit 1
fi
if [[ ! -f "$UNIT_SRC" ]]; then
  echo "Missing $UNIT_SRC" >&2
  exit 1
fi

id "$PAS_USER" >/dev/null 2>&1 || {
  echo "User $PAS_USER does not exist" >&2
  exit 1
}

# Ensure docker + groups
if ! command -v docker >/dev/null 2>&1; then
  echo "docker is not installed; install Docker first (DEPLOYMENT.md §1)" >&2
  exit 1
fi
usermod -aG docker "$PAS_USER" || true
usermod -aG gpio "$PAS_USER" 2>/dev/null || true
systemctl enable docker.service >/dev/null 2>&1 || true
systemctl start docker.service >/dev/null 2>&1 || true

# Log + status dirs (writable by boot user for status/log append)
install -d -o "$PAS_USER" -g "$PAS_USER" -m 755 /var/log/pas
install -d -o "$PAS_USER" -g "$PAS_USER" -m 755 /var/lib/pas

install -o root -g root -m 755 "$SCRIPT_SRC" "$SCRIPT_DST"

# Materialize unit with correct user/paths
tmp_unit=$(mktemp)
sed \
  -e "s|User=ads|User=${PAS_USER}|g" \
  -e "s|Group=ads|Group=${PAS_USER}|g" \
  -e "s|Environment=HOME=/home/ads|Environment=HOME=/home/${PAS_USER}|g" \
  -e "s|Environment=PAS_ROOT=/home/ads/pas-engine|Environment=PAS_ROOT=${PAS_ROOT}|g" \
  -e "s|Environment=PAS_USER=ads|Environment=PAS_USER=${PAS_USER}|g" \
  -e "s|file:///home/ads/pas-engine/DEPLOYMENT.md|file://${PAS_ROOT}/DEPLOYMENT.md|g" \
  "$UNIT_SRC" > "$tmp_unit"
install -o root -g root -m 644 "$tmp_unit" "$UNIT_DST"
rm -f "$tmp_unit"

systemctl daemon-reload

# Avoid double-start races: pas-boot owns ordered Docker→PM2.
# pm2-ads (from `pm2 startup`) still fine as a backup but can race; prefer pas-boot.
if systemctl list-unit-files | grep -q '^pm2-ads\.service'; then
  echo "Note: disabling pm2-ads.service so pas-boot owns host process start order"
  systemctl disable pm2-ads.service >/dev/null 2>&1 || true
  # leave the unit file in place; re-enable if you drop pas-boot later
fi

systemctl enable pas-boot.service
systemctl restart pas-boot.service

echo
echo "Installed pas-boot:"
echo "  script: $SCRIPT_DST"
echo "  unit:   $UNIT_DST"
echo "  user:   $PAS_USER"
echo "  root:   $PAS_ROOT"
echo
systemctl --no-pager --full status pas-boot.service || true
echo
if [[ -f /var/lib/pas/boot-status ]]; then
  echo "boot-status:"
  cat /var/lib/pas/boot-status
fi
echo
echo "Useful commands:"
echo "  journalctl -u pas-boot -b --no-pager"
echo "  cat /var/log/pas/boot.log"
echo "  sudo systemctl start pas-boot   # manual recovery"
