#!/bin/sh
# ─────────────────────────────────────────────────────────────────────────────
# DEPRECATED as of the direct-SIP broadcast model.
# FreeSWITCH now ORIGINATES SIP calls directly to the amp's IP (zones.ip_address),
# so the amp no longer registers to the Pi. A Pi IP change needs NOTHING done on
# the amp — the amp only ever answers calls to its own (static) IP. This script
# is kept for legacy pjsua-registration units only; new deployments don't use it.
# ─────────────────────────────────────────────────────────────────────────────
# pas-set-registrar.sh — point THIS amplifier's pjsua at a new PAS Pi IP.
#
#   Usage:  ./pas-set-registrar.sh 192.168.102.234
#
# Run once on the amp after the Pi's IP has changed. It rewrites config.cfg and restarts
# pjsua correctly. Idempotent — safe to run twice.
#
# WHY THIS EXISTS: the amp hard-codes the Pi's IP in its pjsua config and has no way to
# discover that the Pi moved. So every Pi IP change means updating every amp. This turns
# the manual "sed + pkill + nohup" dance into one command that also gets the pjsua-restart
# detail right (pjsua is an interactive console app; background it without a live stdin and
# it registers once, then quits on EOF, leaving a dead "ghost" registration).
#
# THE REAL FIX is not to change the Pi's IP: pin it with a DHCP reservation on the station
# router, and the amp never needs touching. Use this only when the Pi's address genuinely
# has to change.
#
# ---------------------------------------------------------------------------------------
# NOTE: this runs on the amp (Toradex Colibri iMX6, BusyBox v1.24.1), NOT on the Pi.
# BusyBox coreutils differ from GNU — keep it POSIX: `head -n 1` (NOT `head -1`, which
# BusyBox rejects with "invalid option -- '1'"). If `grep -E` ever errors on an older
# BusyBox, drop the -E and adjust.
# ---------------------------------------------------------------------------------------
set -e

NEW_IP="$1"
CFG="${PAS_AMP_CFG:-/home/root/config.cfg}"
PJSUA="${PAS_AMP_PJSUA:-/home/root/pjsua-arm-angstrom-linux-gnueabi}"

case "$NEW_IP" in
    *[!0-9.]*|"") echo "usage: $0 <new-pi-ip>   e.g. $0 192.168.102.234"; exit 1 ;;
esac
[ -f "$CFG" ]   || { echo "config not found: $CFG"; exit 1; }
[ -x "$PJSUA" ] || { echo "pjsua binary not found/executable: $PJSUA"; exit 1; }

# Find the IP the config currently points at (the registrar line is the source of truth),
# then replace every occurrence of it. In this config the only IPs are the Pi's (the --id
# and --registrar lines), so a global replace is exactly right — and it's what you were
# doing by hand.
OLD_IP=$(grep '^--registrar' "$CFG" | sed 's#.*sip:##; s#:.*##' | head -n 1)
[ -n "$OLD_IP" ] || { echo "could not read current registrar IP from $CFG"; exit 1; }

if [ "$OLD_IP" = "$NEW_IP" ]; then
    echo "config already points at $NEW_IP — leaving it"
else
    cp "$CFG" "$CFG.bak"
    sed -i "s/$OLD_IP/$NEW_IP/g" "$CFG"
    echo "rewrote $OLD_IP -> $NEW_IP (backup: $CFG.bak)"
fi

echo "--- config now ---"
grep -E 'id|registrar' "$CFG" || grep 'id\|registrar' "$CFG"

# Restart pjsua. `tail -f /dev/null | ...` gives it a stdin that never closes, so it stays
# up instead of quitting on EOF the instant it is backgrounded.
echo "--- restarting pjsua ---"
pkill -f pjsua 2>/dev/null || true
sleep 2
cd "$(dirname "$PJSUA")"
nohup sh -c "tail -f /dev/null | $PJSUA --config-file $CFG" > /home/root/pjsua.out 2>&1 &
sleep 3

if pgrep -f pjsua >/dev/null 2>&1; then
    echo "pjsua is running."
else
    echo "WARNING: pjsua does not appear to be running — check /home/root/pjsua.out"
fi

echo
echo "Verify on the Pi that this amp re-registered:"
echo "  docker exec pas-freeswitch fs_cli -x \"sofia status profile internal reg\""
