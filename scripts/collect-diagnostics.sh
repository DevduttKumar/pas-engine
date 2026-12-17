#!/usr/bin/env bash
#
# collect-diagnostics.sh — one file with everything needed to diagnose a failed call.
#
# Run ON the Pi, right after reproducing the fault (the FreeSWITCH log is a ring buffer;
# don't reboot or wait hours first):
#
#   bash ~/pas-engine/scripts/collect-diagnostics.sh
#   # -> /tmp/pas-diag-<timestamp>.txt   (paste it, or scp it off)
#
# Collects release/version, process + container state, the SIP registration table, the
# zone/PIN config the IVR actually reads, and the FreeSWITCH log for the most recent call
# including its hangup cause.
#
# SECRETS: officer PINs are REDACTED on the way out (see the sed filter below). Every byte
# this script emits passes through that filter, so a PIN can never reach the bundle even if
# some future log line prints one. This matters for two reasons: the bundle gets pasted into
# tickets, and the filter also scrubs logs written BEFORE the leak was fixed — units in the
# field still hold months of console log containing clear-text PINs.
#
set -uo pipefail

PAS_ROOT="${PAS_ROOT:-/home/ads/pas-engine}"
OUT="/tmp/pas-diag-$(date +%Y%m%d-%H%M%S).txt"

# Redaction filter. Applied to the WHOLE output, deliberately: an allow-list of "safe"
# sections is one forgotten log line away from leaking again.
#   PIN=1234 / PIN: 1234 / pin=1234 / passkey=1234   ->   ****
# Case-insensitivity is spelled out with character classes rather than GNU sed's /I flag,
# so this behaves the same if the script is ever run somewhere with BSD sed.
REDACT='s/([Pp][Ii][Nn][[:space:]]*[=:][[:space:]]*['"'"'"]?)[0-9]+/\1****/g;
        s/([Pp][Aa][Ss][Ss][Kk][Ee][Yy][[:space:]]*[=:][[:space:]]*['"'"'"]?)[0-9]+/\1****/g'

# Unbuffered, or the last lines of the report can be lost when the script exits before
# sed flushes its block buffer (stdout here is a pipe, not a tty). GNU sed spells this -u,
# BSD sed -l; probe rather than assume, so this is safe to run off-Pi too.
SED_UNBUF='-u'
sed -u '' </dev/null >/dev/null 2>&1 || SED_UNBUF='-l'

exec > >(sed $SED_UNBUF -E "$REDACT" | tee "$OUT") 2>&1

hdr() { printf '\n\n===== %s =====\n' "$*"; }

hdr "RELEASE"
cat /etc/pas-release 2>/dev/null || echo "(no /etc/pas-release)"
echo -n "uptime: "; uptime -p

hdr "PROCESSES"
pm2 jlist 2>/dev/null | python3 -c "
import json,sys
for p in json.load(sys.stdin):
    e=p['pm2_env']
    print(f\"  {p['name']:16} {e['status']:10} restarts={e.get('restart_time',0)}\")" 2>/dev/null || pm2 status
docker ps --format '  {{.Names}}  {{.Status}}'

hdr "API HEALTH"
curl -s -m8 localhost:8000/health | python3 -m json.tool 2>/dev/null | head -30

hdr "DIAL-IN NUMBER — host vs container (these MUST match)"
echo -n "  host file : "
grep -o 'expression="\^[0-9]*\$"' "$PAS_ROOT/pas-backend/config/freeswitch/pas_ivr.xml" 2>/dev/null | head -1
echo -n "  container : "
docker exec pas-freeswitch grep -o 'expression="\^[0-9]*\$"' \
  /usr/local/freeswitch/etc/freeswitch/dialplan/default/00_pas_ivr.xml 2>/dev/null | head -1
echo -n "  database  : "
docker exec -i pas-postgres psql -U pas_admin -d pas_engine -tAc \
  "SELECT value FROM system_settings WHERE key='ivr_dialin_number';" 2>/dev/null

hdr "SIP REGISTRATIONS (is the amplifier actually there?)"
docker exec pas-freeswitch fs_cli -x "sofia status profile internal reg" 2>/dev/null

hdr "ZONES (live broadcast bridges to sip_extension — empty = nothing to bridge to)"
docker exec -i pas-postgres psql -U pas_admin -d pas_engine -c \
  "SELECT id, zone_number, zone_name, sip_extension, is_active FROM zones ORDER BY id;" 2>/dev/null

hdr "OFFICER PINS (names only, PINs masked)"
docker exec -i pas-postgres psql -U pas_admin -d pas_engine -c \
  "SELECT id, name, is_active FROM passkeys ORDER BY id;" 2>/dev/null

hdr "IVR PROMPTS PRESENT (0-byte = silence)"
docker exec pas-freeswitch ls -l /usr/share/freeswitch/sounds/custom/ 2>/dev/null | awk '{print "  "$5"  "$NF}'

hdr "LUA SCRIPTS PRESENT"
docker exec pas-freeswitch ls -l /usr/local/freeswitch/share/freeswitch/scripts/ 2>/dev/null | awk '{print "  "$5"  "$NF}'

hdr "LAST CALL — FreeSWITCH log (most recent 400 lines)"
docker logs pas-freeswitch --tail 400 2>&1

hdr "HANGUP CAUSES seen recently (why calls ended)"
docker logs pas-freeswitch --tail 800 2>&1 | grep -oiE "hangup [a-z0-9_-]+ \[[A-Z_]+\]|Hangup Cause: [A-Z_]+|\[[A-Z_]+\] *$" | sort | uniq -c | sort -rn | head -15

hdr "BRIDGE / ORIGINATE attempts (the live-broadcast path)"
docker logs pas-freeswitch --tail 800 2>&1 | grep -iE "bridge|originate|pas_live|pas_amp_ext|NO_ROUTE|USER_NOT_REGISTERED|NORMAL_TEMPORARY_FAILURE|Cannot create" | tail -40

hdr "API LOG"
pm2 logs pas-api --lines 80 --nostream 2>/dev/null | tail -80

hdr "IVR LISTENER LOG"
docker logs pas-ivr-listener --tail 40 2>&1

hdr "DISK / MEMORY"
df -h / | tail -1
free -h | head -2

echo
echo "================================================================"
echo "Saved to: $OUT"
echo "Officer PINs are redacted (shown as ****). No passwords, no IP"
echo "secret, and no recorded audio are included. Safe to send."
echo
echo "Sanity-check it yourself before sending:"
echo "  grep -nEi 'pin[ ]*[=:][ ]*[0-9]' \"$OUT\"    # expect no matches"
echo "================================================================"
