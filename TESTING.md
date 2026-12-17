# PAS Engine — Feature Testing Guide

How to verify the Settings-page features (alerts, IVR dial-in number, NTP) and the Announcements
refresh button on a Raspberry Pi.

**None of these features require the PA amplifier.** See [§6](#6-what-you-cannot-test-without-the-amplifier)
for what genuinely does.

Prerequisites: the stack is up per [DEPLOYMENT.md](DEPLOYMENT.md) — `pm2 status` shows `pas-api`
and `pas-dashboard` online, and `docker compose ps` shows postgres/redis/freeswitch up.

---

## 0. Get an admin token

Everything under `/api/settings/*` requires a valid admin JWT. (Most older `/api/*` routes do not
— that is a known pre-existing gap, not something these features introduced.)

```bash
TOKEN=$(curl -s -X POST localhost:8000/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"super_admin","password":"super_secret_password"}' \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
echo "${TOKEN:0:20}..."   # non-empty means login worked
```

A request without the header must fail:

```bash
curl -s -o /dev/null -w '%{http_code}\n' localhost:8000/api/settings/alerts
# -> 403 (FastAPI's HTTPBearer). The assertion that matters: it must NOT be 200.
```

---

## 1. Announcements refresh button

No amplifier, no FreeSWITCH — just API + Postgres + dashboard.

A fresh database has no announcements, so the page correctly reads "No announcements found"; the
button still proves the refetch fires. To get a visible row:

```bash
docker exec -i pas-postgres psql -U pas_admin -d pas_engine -c \
  "INSERT INTO announcement_logs (client_id, call_uuid, status, duration_seconds)
   VALUES (1, 'test-uuid-1', 'completed', 12);"
```

Browse `http://<pi-ip>:3000` → log in → **Announcements** → click **Refresh**. The new row appears
without a page reload. Insert a second row while the page is open and click Refresh again to
confirm it picks up changes.

---

## 2. SNMP alerts

Alerts are **SNMP traps** to the station NMS (email/SMTP was removed). You need a trap receiver on
the LAN — the real NMS, or `snmptrapd` (from net-snmp) for testing — listening on UDP **162**.

Via the UI: **Settings → Alerts** → enter the NMS host, port (162), version (v2c), community
(e.g. `public`) → toggle **SNMP Traps** on → **Save Alert Settings** → **Send Test Trap**.

Via curl:

```bash
curl -s localhost:8000/api/settings/alerts -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

curl -s -X PUT localhost:8000/api/settings/alerts -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"snmp_enabled":true,"snmp_nms_host":"192.168.1.10",
       "snmp_nms_port":162,"snmp_version":"v2c","snmp_community":"public"}'

curl -s -X POST localhost:8000/api/settings/alerts/test-snmp -H "Authorization: Bearer $TOKEN"
# -> {"status":"success","message":"Test trap sent to 192.168.1.10:162"}
```

Verify the trap actually **arrives and decodes** at the receiver. With `snmptrapd` on the NMS
machine (unprivileged test port shown; real NMS uses 162):

```bash
sudo /usr/sbin/snmptrapd -f -Lo -c <(echo 'disableAuthorization yes') 127.0.0.1:1620
# then point snmp_nms_port at 1620 and Send Test Trap — you should see the varbinds decoded:
#   enterprises.<PEN>.1.4 = STRING: "PAS_TEST_TRAP"   (name)
#   enterprises.<PEN>.1.5 = STRING: "..."             (message)
```

Things worth asserting:

- The dashboard's **version and community** must match the receiver — a v2c NMS silently drops a v3
  trap. (Both are honoured per-send.)
- Nothing is sent until SNMP is **enabled** and an **NMS host** is set; otherwise the alert is
  recorded locally and logged as "SNMP not configured".
- The enterprise OID defaults to a **placeholder** (`...99999`); set `PAS_ENTERPRISE_PEN` to
  Autometers' real IANA number for production so the NMS can map the varbinds.

To exercise a *real* alert end-to-end, stop a monitored service and wait ~30s for the health
monitor to fire (a trap goes out only if SNMP is enabled + an NMS is configured):

```bash
docker stop pas-redis && sleep 40 && docker start pas-redis
pm2 logs pas-api --lines 30 --nostream | grep -i 'HealthAlerts'
```

---

## 3. IVR dial-in number

Needs FreeSWITCH up and a SIP softphone. **No amplifier.**

```bash
curl -s -X PUT localhost:8000/api/settings/ivr -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"number":"4000"}'
# -> {"status":"success","data":{"number":"4000"},"reloaded":true, ...}
```

Confirm the dialplan was rewritten (this is the only numeric `destination_number` condition in the
file; every other one is `^pas_...$`):

```bash
grep -n 'field="destination_number"' pas-backend/config/freeswitch/pas_ivr.xml | head -1
# -> 4:    <condition field="destination_number" expression="^4000$">

docker exec pas-freeswitch fs_cli -x 'reloadxml'    # belt & braces; the API already did this
```

Then register a softphone (Zoiper / Linphone / MicroSIP) to `<pi-ip>:5060` as a FreeSWITCH default
directory user — e.g. extension **1001**, password **1234** — and dial **4000**.

**Hearing the welcome prompt is the pass condition.** It proves the dialplan rewrite and the live
`reloadxml` both worked.

> If the call connects but you hear **silence**, that is almost certainly missing prompt audio, not
> a broken dialplan. `*.wav` is gitignored, so a fresh clone ships zero IVR audio — run
> `scripts/download_piper_voices.sh` then `scripts/generate_ivr_prompts.py` (see DEPLOYMENT.md §4).

Validation / failure modes to check:

```bash
curl -s -X PUT localhost:8000/api/settings/ivr -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"number":"9"}'      # -> 400, too short
curl -s -X PUT localhost:8000/api/settings/ivr -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"number":"abc"}'    # -> 400, non-numeric
```

With FreeSWITCH stopped, the call still returns `"status":"success"` with `"reloaded":false` and a
message saying it will apply on the next FreeSWITCH start — the dialplan file is written either
way. That is intended, not a bug.

Restore the original number when done: `-d '{"number":"9090"}'`.

---

## 4. NTP time synchronization

Install the privileged helper first — see [DEPLOYMENT.md §7](DEPLOYMENT.md). Without it, the API
saves the server but reports `applied: false`.

**Test against `pool.ntp.org` first.** It validates the helper, the sudoers grant, and the
daemon detection without waiting on the client's master-clock IP. Switching to the master clock
later is just changing the field.

```bash
curl -s -X PUT localhost:8000/api/settings/ntp -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"server":"pool.ntp.org"}'
# -> {"status":"success","applied":true,"message":"Time source set to pool.ntp.org. OK: ..."}

cat /etc/systemd/timesyncd.conf.d/pas-ntp.conf   # or /etc/chrony/conf.d/pas-ntp.conf
timedatectl status                               # "System clock synchronized: yes" (may take ~1 min)

curl -s localhost:8000/api/settings/ntp -H "Authorization: Bearer $TOKEN"
# -> {"server":"pool.ntp.org","ntp_enabled":true,"synchronized":true,"timezone":"..."}
```

The UI equivalent is **Settings → Time Synchronization (NTP)**, which also shows a live
synchronized / not-synchronized indicator.

Injection and validation are rejected at both the API and inside the helper script:

```bash
curl -s -X PUT localhost:8000/api/settings/ntp -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"server":"bad;rm -rf /"}'   # -> 400
```

---

## 4b. IP address change (dashboard)

Install the helper and sudoers grant first — see [DEPLOYMENT.md §7b](DEPLOYMENT.md). The change is
driven entirely from **Settings → Network** — no external tool, no secret to set.

> **Do the first run with a monitor and keyboard attached, or over Wi-Fi**, so that a mistake in
> the *setup* (missing sudoers grant, wrong interface) doesn't cost you a site visit. Once you have
> seen the revert work once, the safety net is doing its job and you can trust it.

### The happy path, and the point of the whole feature

In the dashboard: **Settings → Network** shows the current address. Enter a new IP / mask / gateway
and click **Apply Address**. The dashboard warns you it will move, then opens the new address in a
new tab. (The same thing over the API, for scripted checks:)

```bash
# Current state (also shows any pending change + its countdown)
curl -s localhost:8000/api/settings/network -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# Apply a new address with a 120s confirmation window.
curl -s -X PUT localhost:8000/api/settings/network -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"address":"192.168.1.50","netmask":"255.255.255.0","gateway":"192.168.1.1"}'
```

The box is now on `192.168.1.50` — **and it is not permanent.** Prove the safety net before you
prove the feature:

1. **Do nothing for two minutes.** The Pi puts the old address back by itself. This is the single
   most important behaviour in the feature; watch it happen at least once.
2. Now do it again, browse to `http://192.168.1.50:3000` (the new tab does this for you), log in,
   and on **Settings → Network** press **Keep This Address**. It sticks, survives `sudo reboot`,
   and `nmcli con show` lists a `pas-net` profile with `autoconnect: yes`.

Confirm SIP followed the address (this is what the earlier field bug was): after Apply, sofia must
be RUNNING on the **new** IP —

```bash
docker exec pas-freeswitch fs_cli -x "sofia status" | grep -i internal
# -> internal ... sip:mod_sofia@192.168.1.50:5060 ... RUNNING
```

### Things that must be refused

Each of these would otherwise strand the unit. None of them should change the address (the API
returns 400; the interface does not move):

```bash
# gateway outside the subnet / network / broadcast / not-an-address
for gw in '10.9.9.1' ; do curl -s -X PUT localhost:8000/api/settings/network \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d "{\"address\":\"192.168.1.50\",\"netmask\":\"24\",\"gateway\":\"$gw\"}"; echo; done
```

Point it at an IP another device already holds and it is refused too — the ARP probe catches it
before the change is applied (needs `iputils-arping`).

### Crash and power-cut safety

```bash
# Apply a change, then hard-kill the daemon mid-window:
pm2 stop pas-ipcfg && pm2 start pas-ipcfg
# -> on startup it finds the unconfirmed change and reverts it. Check: pm2 logs pas-ipcfg

# Apply a change, then pull the power. On boot the Pi is back on the OLD address:
# the old NetworkManager profile still has autoconnect=yes until you confirm.
```

> **After a *confirmed* change**, re-point each zone amplifier at the new IP
> (`deploy/amp/pas-set-registrar.sh <new-ip>` on the amp) or the zone goes silent — the amp
> hard-codes the Pi's address.

---

## 5. Regression check

These features touched shared code (`auth.py`, `main.py`, `health_alerts.py`), so confirm nothing
existing broke:

```bash
curl -s localhost:8000/health | python3 -m json.tool   # all components healthy
curl -s localhost:8000/ready
curl -s 'localhost:8000/api/logs?page=1&limit=5' | python3 -m json.tool
pm2 logs pas-api --lines 40 --nostream                 # no tracebacks on startup
```

Log in to the dashboard and click through Announcements / Users / Zones / TTS Studio / System
Health / Settings — all six tabs should render.

---

## 6. What you CANNOT test without the amplifier

Only the **final audio delivery** step of a broadcast. PIN auth, zone selection, the action menu,
and recording all work without it.

Expect these to fail with no amp attached — **this is correct behaviour, not a bug**:

- **Option 2 (live broadcast)** — bridges to `user/<zone sip_extension>`; there is no such
  SIP registration, so the bridge fails.
- **Option 1 (recorded)** — records the announcement to disk fine, then fails to originate to the
  amp for playback.

Separately, and importantly: the client's test report notes *"broadcasting stops when the amplifier
is powered off and back on during a call."* That is a **board-side pjsua/firmware issue** — the
amplifier re-registers but stops auto-answering. It is not a defect in this codebase and cannot be
fixed here. See the "Open issue at handoff" section of [HANDOFF.md](HANDOFF.md).

---

## 7. Known limitations

- **SNMP is the only alert channel, and it needs an NMS.** Email was removed. Traps are wired and
  send for real (`pysnmp-lextudio` is in `requirements.txt`), but nothing is delivered until the
  site has an SNMP trap receiver and it is enabled + configured in Settings → Alerts. The client
  has **no NMS yet**, so until they stand one up there is no delivered alerting — verify with
  `snmptrapd` (see §2) against a stand-in receiver in the meantime.
- **Auth coverage is partial.** Only `/api/settings/*` requires a token; most other `/api/*` routes
  remain unauthenticated and CORS is `*`. Pre-existing, worth hardening separately.
- The `broadcast_sessions` table referenced by `POST /api/broadcast/notify`
  (`app/main.py:773`) has **no DDL in any migration or schema file** — that endpoint will error at
  runtime. Pre-existing latent bug, unrelated to these features.
