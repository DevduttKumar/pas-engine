#!/usr/bin/env bash
#
# apply-rtp-update.sh — apply the native-amplifier update on a running PAS
# appliance, then verify each zone's amplifier actually accepts a session.
#
# Run ON THE PI as ads, after extracting the update bundle over ~/pas-engine:
#   bash ~/pas-engine/deploy/apply-rtp-update.sh
#
# What changed in this update:
#   Announcements are now delivered over the amplifier's OWN protocol — a
#   control session on TCP 9999 identified by [USER][ZONE], then RTP L16 audio
#   to the amp's built-in receiver on 5009. Nothing has to be installed or kept
#   running on the amplifier any more, so a power-cycle can no longer mute it.
#
# What it does:
#   1. Applies migration 011 (amp user/zone fields, audio port 5009)
#   2. Restarts pas-api and checks health
#   3. Rebuilds the dashboard (several minutes on a Pi) and restarts it
#   4. Verifies EVERY active zone by opening a real session on its amplifier
#
# It does NOT touch: .env, recordings, IVR prompts, Postgres data.

set -euo pipefail
PAS_ROOT="${PAS_ROOT:-$HOME/pas-engine}"
log() { echo; echo "=== [amp-update] $*"; }

log "1/4 Applying migration 011"
docker exec -i pas-postgres psql -U pas_admin -d pas_engine \
  < "$PAS_ROOT/pas-backend/migrations/011_amp_native_protocol.sql"

log "2/4 Restarting pas-api"
pm2 restart pas-api --update-env >/dev/null
sleep 4
curl -sf http://127.0.0.1:8000/health >/dev/null && echo "API healthy"

# The IP-config daemon is a SEPARATE process; restart it too or a changed
# ip_config_listener.py stays dormant while the old code keeps running (this
# is how a removed IP revert-timer kept firing after an update).
if pm2 describe pas-ipcfg >/dev/null 2>&1; then
  pm2 restart pas-ipcfg --update-env >/dev/null && echo "pas-ipcfg restarted"
  pm2 save >/dev/null 2>&1 || true
elif systemctl list-unit-files 2>/dev/null | grep -q '^pas-ipcfg'; then
  sudo -n systemctl restart pas-ipcfg 2>/dev/null && echo "pas-ipcfg (systemd) restarted" \
    || echo "NOTE: restart pas-ipcfg by hand — 'sudo systemctl restart pas-ipcfg'"
else
  echo "NOTE: pas-ipcfg not found under pm2 or systemd — restart the IP daemon by hand"
fi

log "3/4 Rebuilding dashboard (this takes a few minutes)"
cd "$PAS_ROOT/pas-dashboard"
NODE_OPTIONS=--max-old-space-size=768 npm run build
cp -r public .next/standalone/
cp -r .next/static .next/standalone/.next/
pm2 restart pas-dashboard >/dev/null
echo "Dashboard rebuilt and restarted"

log "4/4 Verifying each zone's amplifier"
echo "Zones configured:"
docker exec pas-postgres psql -U pas_admin -d pas_engine -tc \
  "SELECT zone_number, zone_name, ip_address, amp_source_name,
          COALESCE(amp_zone_name, 'ZONE' || lpad(zone_number, 2, '0')) AS amp_zone
     FROM zones WHERE is_active ORDER BY zone_number;"

RESULT=0
ZONES=$(docker exec pas-postgres psql -U pas_admin -d pas_engine -tAc \
  "SELECT zone_number FROM zones WHERE is_active ORDER BY zone_number;")
if [[ -z "$ZONES" ]]; then
  echo "No active zones configured — add one in the dashboard, then re-run."
else
  for Z in $ZONES; do
    OUT=$(curl -s -X POST -d "zone_number=$Z" http://127.0.0.1:8000/api/broadcast/test || true)
    if grep -q '"ok"[[:space:]]*:[[:space:]]*true' <<<"$OUT"; then
      echo "zone $Z : PASS — $(sed -n 's/.*"message"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' <<<"$OUT")"
    else
      echo "zone $Z : FAIL — $(sed -n 's/.*"message"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' <<<"$OUT")"
      RESULT=1
    fi
  done
fi

if [[ $RESULT -eq 0 ]]; then
  log "UPDATE COMPLETE — every amplifier accepted a session. Ready for a test call."
else
  cat <<'HINT'

=== SOME ZONES FAILED ===
The amplifier refused the session. Check, in the dashboard (Zones -> edit):
  * "unknown ZONE name"  -> the zone number must match the amp's own zone
                            number. Read NAME from the amp's config.xml:
                            ZONE04 means this zone must be numbered 4.
  * "unknown USER name"  -> the User Name field must be a source slot defined
                            on the amp (usually PSB01).
  * "cannot reach amp"   -> wrong Amplifier IP, or the amp is powered off.
After fixing, press "Test connection" in the zone editor — no re-run needed.
HINT
  log "UPDATE APPLIED BUT SOME ZONES FAILED — see the hints above."
fi
exit $RESULT
