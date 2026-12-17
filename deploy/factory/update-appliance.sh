#!/usr/bin/env bash
#
# update-appliance.sh — apply a software update to a running PAS appliance
# WITHOUT reflashing the whole card (keeps Postgres volume / site config).
#
# Usage (on the Pi, as ads or root):
#
#   # From a release tarball / rsync tree already at PAS_ROOT:
#   sudo bash deploy/factory/update-appliance.sh
#
#   # From a directory that was rsynced from the build machine:
#   sudo PAS_ROOT=/home/ads/pas-engine bash deploy/factory/update-appliance.sh
#
# What it updates:
#   - host Python deps (venv)
#   - dashboard production build
#   - docker compose images (up -d --build)
#   - boot scripts / NTP helper / version stamp
#   - PM2 restart
#
# What it preserves:
#   - Postgres data volume (zones, PINs, settings, setup_complete)
#   - .env secrets
#   - recordings (unless you delete them)
#
# Production-line policy: see deploy/factory/README.md
#
set -euo pipefail

PAS_ROOT="${PAS_ROOT:-/home/ads/pas-engine}"
PAS_USER="${PAS_USER:-ads}"
VERSION_FILE="${PAS_ROOT}/deploy/factory/VERSION"
COMPOSE_FILE="${PAS_ROOT}/pas-backend/docker/docker-compose.yml"
SKIP_DASHBOARD_BUILD="${SKIP_DASHBOARD_BUILD:-0}"
SKIP_DOCKER_BUILD="${SKIP_DOCKER_BUILD:-0}"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo bash deploy/factory/update-appliance.sh" >&2
  exit 1
fi

[[ -d "$PAS_ROOT" ]] || { echo "PAS_ROOT missing: $PAS_ROOT" >&2; exit 1; }
[[ -f "$VERSION_FILE" ]] || { echo "Missing VERSION file" >&2; exit 1; }
VERSION=$(tr -d '[:space:]' < "$VERSION_FILE")

log() { echo "[pas-update $(date -Is)] $*"; }

log "Updating appliance to v${VERSION} (root=${PAS_ROOT})"

# 1. Version stamp
printf 'PAS_VERSION=%s\nPAS_BUILT_AT=%s\nPAS_ROOT=%s\nPAS_UPDATE=1\n' \
  "$VERSION" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$PAS_ROOT" > /etc/pas-release
cp "$VERSION_FILE" /etc/pas-version

# 2. Boot + NTP helpers
if [[ -f "${PAS_ROOT}/deploy/install-pas-boot.sh" ]]; then
  PAS_ROOT="$PAS_ROOT" PAS_USER="$PAS_USER" bash "${PAS_ROOT}/deploy/install-pas-boot.sh" || true
fi
if [[ -f "${PAS_ROOT}/deploy/pas-set-ntp.sh" ]]; then
  install -o root -g root -m 755 "${PAS_ROOT}/deploy/pas-set-ntp.sh" /usr/local/sbin/pas-set-ntp.sh
fi
if [[ -f "${PAS_ROOT}/deploy/factory/pas-firstboot-identity.sh" ]]; then
  install -o root -g root -m 755 "${PAS_ROOT}/deploy/factory/pas-firstboot-identity.sh" \
    /usr/local/sbin/pas-firstboot-identity.sh
fi

# 2b. IP-address change helper + sudoers grant + state dir (v1.3.0+)
if [[ -f "${PAS_ROOT}/deploy/pas-set-ip.sh" ]]; then
  install -o root -g root -m 755 "${PAS_ROOT}/deploy/pas-set-ip.sh" /usr/local/sbin/pas-set-ip.sh
  install -d -o "$PAS_USER" -g "$PAS_USER" -m 755 /var/lib/pas
  printf '%s\n' "${PAS_USER} ALL=(root) NOPASSWD: /usr/local/sbin/pas-set-ip.sh" > /etc/sudoers.d/pas-ip
  chmod 440 /etc/sudoers.d/pas-ip
  visudo -c -f /etc/sudoers.d/pas-ip
  command -v arping >/dev/null 2>&1 || apt-get install -y iputils-arping || \
    log "WARN: could not install iputils-arping (duplicate-address check will be skipped)"
  log "IP-change helper installed"
else
  log "WARN: deploy/pas-set-ip.sh missing — IP change will not work on this unit"
fi

# 2c. GPIO for the status LEDs (v1.3.1+). These are APT packages the venv cannot see;
#     pas-led runs under the SYSTEM python3 (set in ecosystem.config.js). Without them the
#     LED daemon silently drops to mock mode and no LED ever lights.
if ! python3 -c "import gpiozero, lgpio" >/dev/null 2>&1; then
  apt-get install -y python3-gpiozero python3-lgpio || \
    log "WARN: gpiozero/lgpio not installed — status LEDs will be dead (mock mode)"
fi
usermod -aG gpio "$PAS_USER" 2>/dev/null || true

# 3. Backend deps
log "Installing Python requirements into venv"
sudo -u "$PAS_USER" -H bash -lc "
  set -e
  cd '${PAS_ROOT}/pas-backend'
  if [[ ! -d venv ]]; then python3 -m venv venv; fi
  source venv/bin/activate
  pip install -U pip wheel
  pip install -r requirements.txt
"

# 3b. IVR prompt WAVs — generate only if missing (never clobber existing/custom prompts).
#     They are gitignored, so a code-only update leaves them absent and the IVR plays
#     silence. This is the "audio not playing in the IVR" fault.
SOUNDS_DIR="${PAS_ROOT}/pas-backend/config/freeswitch/sounds/custom"
if [[ ! -s "${SOUNDS_DIR}/welcome.wav" ]]; then
  log "IVR prompts missing — generating with Piper (one-time)"
  sudo -u "$PAS_USER" -H bash -lc "
    set -e
    cd '${PAS_ROOT}/pas-backend'
    source venv/bin/activate
    bash scripts/download_piper_voices.sh models/piper || true
    python3 scripts/generate_ivr_prompts.py || true
  " || log "WARN: IVR prompt generation failed — run scripts/generate_ivr_prompts.py by hand"
else
  log "IVR prompts present — leaving as-is"
fi

# 4. Dashboard build
if [[ "$SKIP_DASHBOARD_BUILD" != "1" ]]; then
  log "Building dashboard (this can take several minutes on Pi)"
  sudo -u "$PAS_USER" -H bash -lc "
    set -e
    cd '${PAS_ROOT}/pas-dashboard'
    npm ci
    NODE_OPTIONS=--max-old-space-size=768 npm run build
    cp -r public .next/standalone/
    cp -r .next/static .next/standalone/.next/
  "
else
  log "Skipping dashboard build (SKIP_DASHBOARD_BUILD=1)"
fi

# 5. Docker stack
log "Refreshing Docker compose stack"
if [[ "$SKIP_DOCKER_BUILD" == "1" ]]; then
  docker compose -f "$COMPOSE_FILE" up -d --remove-orphans
else
  docker compose -f "$COMPOSE_FILE" up -d --build --remove-orphans
fi

# 5a. Re-stamp the configured dial-in number into the freshly-shipped dialplan.
# The release ships pas_ivr.xml with the DEFAULT entry (^9090$). A site sets its
# real dial-in number at setup (write_dialplan_number → dialplan + system_settings),
# so without this step every software update would silently revert that number and
# the IVR would stop answering the number staff actually dial. Read it back from the
# DB and rewrite the single numeric destination_number entry IN PLACE (same inode);
# the FreeSWITCH restart in 5b then loads it.
IVR_XML="${PAS_ROOT}/pas-backend/config/freeswitch/pas_ivr.xml"
if [[ -f "$IVR_XML" ]]; then
  for i in $(seq 1 15); do
    docker exec pas-postgres pg_isready -U pas_admin -d pas_engine >/dev/null 2>&1 && break
    sleep 2
  done
  DIALIN=$(docker exec pas-postgres psql -U pas_admin -d pas_engine -tAc \
    "SELECT value FROM system_settings WHERE key='ivr_dialin_number';" 2>/dev/null | tr -d '[:space:]' || true)
  if [[ -n "${DIALIN:-}" ]]; then
    sed -i -E "s/(field=\"destination_number\" expression=\")\^[0-9]+\\\$/\1^${DIALIN}\$/" "$IVR_XML"
    log "Re-stamped configured dial-in number ${DIALIN} into dialplan (was reset to default by the update)"
  else
    log "No dial-in number configured yet — leaving dialplan default in place"
  fi
fi

# 5b. Restart FreeSWITCH so it re-reads its BIND-MOUNTED files. This update overlays code
# with rsync, which replaces pas_ivr.xml / the Lua scripts / the prompt WAVs with NEW inodes.
# A single-file bind mount binds the inode at container-start, so an unchanged-config
# `compose up -d` leaves FreeSWITCH pinned to the OLD inodes — the dialplan you just shipped
# (and any dial-in number change afterwards) never reaches it until the container restarts.
if docker ps --format '{{.Names}}' | grep -qx pas-freeswitch; then
  log "Restarting FreeSWITCH to pick up updated dialplan / Lua / prompts"
  docker restart pas-freeswitch >/dev/null 2>&1 || true
fi

# 6. Apply any new SQL migrations that are safe to re-run (IF NOT EXISTS / ON CONFLICT)
if docker exec pas-postgres pg_isready -U pas_admin -d pas_engine >/dev/null 2>&1; then
  log "Applying additive migrations (006–011 if present)"
  for m in 006_system_settings.sql 007_setup_complete.sql 008_call_audit_columns.sql \
           009_zone_broadcast_mode.sql 010_rtp_only_broadcast.sql 011_amp_native_protocol.sql; do
    f="${PAS_ROOT}/pas-backend/migrations/${m}"
    if [[ -f "$f" ]]; then
      docker exec -i pas-postgres psql -U pas_admin -d pas_engine < "$f" || true
    fi
  done
fi

# 7. Restart host processes — recreate from the CURRENT ecosystem, not a plain restart.
#    `pm2 restart all` keeps each app's OLD interpreter/env and never starts a newly-added
#    app — so pas-led would stay on the venv python (mock GPIO) and pas-ipcfg (the IP
#    daemon, new in v1.3.0) would never start. `pm2 kill` drops the daemon; the fresh
#    daemon started below inherits this sudo session's group list (now including `gpio`
#    from the usermod above) and applies the current ecosystem.config.js verbatim.
log "Restarting PM2 apps from ecosystem.config.js"
sudo -u "$PAS_USER" -H bash -lc "
  cd '${PAS_ROOT}'
  pm2 kill 2>/dev/null || true
  pm2 start ecosystem.config.js
  # 90-day log rotation for the PM2 apps. pm2-logrotate keeps a fixed FILE count,
  # not a time window, so rotate once per day and retain 90 days' worth (gzipped).
  # max_size is a safety valve: a chatty day still rotates instead of ballooning.
  # 'pm2 kill' above dropped the module process, so (re)install brings it back.
  pm2 install pm2-logrotate || echo '[pas-update] WARN: pm2-logrotate install failed (needs internet); logs will not rotate'
  pm2 set pm2-logrotate:rotateInterval '0 0 * * *'
  pm2 set pm2-logrotate:retain 90
  pm2 set pm2-logrotate:compress true
  pm2 set pm2-logrotate:max_size 50M
  pm2 save
"

# 8. Health (API can take 30–60s after a full restart)
log "Waiting for API /ready..."
ready=0
for i in $(seq 1 45); do
  if curl -sf --connect-timeout 2 http://127.0.0.1:8000/ready >/dev/null; then
    ready=1
    log "API ready OK (attempt ${i}) — update complete (v${VERSION})"
    break
  fi
  sleep 2
done
if [[ "$ready" -ne 1 ]]; then
  log "WARNING: API not ready after ~90s — check: pm2 logs pas-api ; docker compose ps"
  exit 1
fi

cat /etc/pas-release
