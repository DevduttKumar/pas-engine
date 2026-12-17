# PAS Engine — Troubleshooting & Solutions Guide

**Audience:** field engineers, factory QA, developers supporting a Pi appliance.  
**Goal:** when the PAS system misbehaves, find the symptom here and apply a known fix.

Companion docs: [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md) · [DEPLOYMENT.md](DEPLOYMENT.md) · [TESTING.md](TESTING.md) · [deploy/factory/README.md](deploy/factory/README.md)

---

## 0. First 5 minutes (always do this)

On the Pi (`ssh ads@<pi-ip>`):

```bash
# 1. Release & boot status
cat /etc/pas-release 2>/dev/null
cat /var/lib/pas/boot-status 2>/dev/null
systemctl is-active pas-boot docker

# 2. Host processes
pm2 status
curl -sf http://127.0.0.1:8000/ready && echo " API ready"
curl -sf http://127.0.0.1:8000/health | python3 -m json.tool | head -40

# 3. Docker
cd ~/pas-engine/pas-backend/docker
docker compose ps
docker ps --format 'table {{.Names}}\t{{.Status}}'

# 4. FreeSWITCH / SIP
docker exec pas-freeswitch fs_cli -x "status" | head -15
docker exec pas-freeswitch fs_cli -x "sofia status profile internal reg"

# 5. Disk & memory
df -h / ; free -h
```

**Manual stack revive (safe first recovery):**

```bash
sudo systemctl start pas-boot
# or
cd ~/pas-engine && pm2 resurrect || pm2 start ecosystem.config.js
cd ~/pas-engine/pas-backend/docker && docker compose up -d
```

---

## 1. Symptom index

| Symptom | Jump to |
|---------|---------|
| Nothing after power-on / no dashboard | [§2 Boot & pas-boot](#2-boot--pas-boot) |
| API down / 502 / dashboard empty | [§3 API & dashboard](#3-api--dashboard-pm2) |
| Cannot place SIP call / “Temporarily Unavailable” | [§4 SIP & IVR dial](#4-sip--ivr-cannot-place-call) |
| Welcome silence / no PIN prompt | [§5 IVR audio](#5-ivr-audio-prompts) |
| Wrong words / stutter / robotic voice | [§6 TTS quality](#6-tts--voice-quality) |
| After confirm: no goodbye, call stuck | [§7 Hangup / goodbye](#7-record-confirm-goodbye--hangup) |
| Live broadcast drops ~10s or silent amp | [§8 Amp & live](#8-amplifier--live--recorded-broadcast) |
| SSH port 22 closed after flash | [§9 SSH](#9-ssh-unreachable-after-flash) |
| Setup wizard missing or loops | [§10 Wizard & settings](#10-setup-wizard--settings) |
| LEDs dark / always mock | [§11 LEDs](#11-gpio-leds) |
| Email alerts fail | [§12 Alerts](#12-email-alerts) |
| NTP wrong time | [§13 NTP](#13-ntp) |
| **Hercules cannot change the IP / commands refused** | [§13b IP address change](#13b-device-ip-address-change-hercules) |
| **Unit vanished after an IP change** | [§13b.4 Unit unreachable](#13b4-the-unit-is-unreachable-after-a-change) |
| **System Health → Logs shows nothing** | [§3.4 Logs panel](#34-system-health--logs-panel-empty) |
| Disk full / TTS cache fail | [§14 Disk & storage](#14-disk--storage) |
| FreeSWITCH container crash-loop | [§15 FreeSWITCH container](#15-freeswitch-container) |
| Factory / golden image issues | [§16 Factory](#16-factory--golden-image) |

---

## 2. Boot & pas-boot

### 2.1 Pi boots but PAS does not start

**Checks**

```bash
systemctl status pas-boot --no-pager
journalctl -u pas-boot -b --no-pager | tail -80
cat /var/log/pas/boot.log 2>/dev/null
cat /var/lib/pas/boot-status 2>/dev/null
```

**Solutions**

| Cause | Fix |
|-------|-----|
| Unit not installed | `sudo bash ~/pas-engine/deploy/install-pas-boot.sh` |
| Docker not running | `sudo systemctl enable --now docker` then `sudo systemctl start pas-boot` |
| PM2 not in path for user | As `ads`: `pm2 startup` (follow printed command), `pm2 save` |
| Boot script failed mid-way | Read log; fix Docker/PM2; re-run `sudo systemctl start pas-boot` |

### 2.2 After power cut, services partial

```bash
sudo systemctl start pas-boot
pm2 status
docker compose -f ~/pas-engine/pas-backend/docker/docker-compose.yml ps
```

Wait 30–60s for FreeSWITCH + API ready before testing SIP.

---

## 3. API & dashboard (PM2)

### 3.1 `curl localhost:8000/ready` fails

```bash
pm2 logs pas-api --lines 80 --nostream
cd ~/pas-engine/pas-backend && source venv/bin/activate
# env loaded?
grep -E 'DB_|FS_|SECRET' .env | sed 's/=.*/=***/'
```

| Cause | Fix |
|-------|-----|
| Process crashed | `pm2 restart pas-api` |
| Postgres down | `docker start pas-postgres` / compose `up -d` |
| Wrong `DB_HOST` | Host deploy needs `DB_HOST=localhost` (not `postgres`) |
| Missing `.env` | Copy from `.env.example` and set secrets (do not re-clone over `.env`) |
| Port busy | `ss -lntp \| grep 8000`; kill stray uvicorn |

### 3.2 Dashboard blank or wrong API host

| Cause | Fix |
|-------|-----|
| `NEXT_PUBLIC_API_URL=http://localhost:8000` baked at build | Rebuild dashboard **without** that env so browser uses `<page-host>:8000` |
| Standalone missing static | After `npm run build`: `cp -r public .next/standalone/` and `cp -r .next/static .next/standalone/.next/` then `pm2 restart pas-dashboard` |
| pas-dashboard offline | `pm2 restart pas-dashboard` |

### 3.3 Login fails

```bash
# Test API auth
curl -s -X POST localhost:8000/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"super_admin","password":"super_secret_password"}'
```

| Cause | Fix |
|-------|-----|
| Wrong password | Reset via DB or `scripts/create_admin.py` |
| DB empty / wiped | Restore backup or re-run setup wizard / seed admin |

### 3.4 System Health → Logs panel empty

```bash
# what each source actually returns
for s in all api call freeswitch database; do
  printf "%-11s " "$s"
  curl -s "localhost:8000/api/dashboard/logs?source=$s&limit=50" \
    | python3 -c "import json,sys; print(len(json.load(sys.stdin).get('data',[])),'log(s)')"
done

# did pas-api attach to the FreeSWITCH event stream?
pm2 logs pas-api --lines 60 --nostream | grep -i "FreeSWITCH event logging attached"
```

| Symptom | Cause | Fix |
|---------|-------|-----|
| **FreeSWITCH** logs empty | pas-api never attached to ESL | Look for `FreeSWITCH event logging attached`. If absent, FreeSWITCH is down or ESL is unreachable → `docker compose up -d freeswitch`, then `pm2 restart pas-api`. It retries on its own with backoff, so give it ~60s. |
| **FreeSWITCH** logs empty on an old build | Pre-v1.3.0 image | `add_freeswitch_log()` had **no callers** before v1.3.0 — the filter could never fill. Update the appliance. |
| **Call** / **Database** empty on a new unit | Nothing has happened yet | Correct, not a fault. Both are driven by `announcement_logs`, which the factory seal deliberately empties. They populate on first real use. |
| **MinIO** option present | Pre-v1.3.0 image | MinIO was never deployed in this product. Removed in v1.3.0 along with the dead health tile and a storage monitor that dialled `minio:9000` every 15 min and logged an error forever. |
| **All Logs** empty but a single source works | Pre-v1.3.0 API | `?source=all` matched no branch and returned `[]`. Fixed in v1.3.0. |

---

## 4. SIP & IVR: cannot place call

### 4.1 Softphone: “Temporarily Unavailable” / 480

**Most common:** dialed number ≠ dialplan entry.

```bash
# What number is configured?
docker exec -i pas-postgres psql -U pas_admin -d pas_engine -c \
  "SELECT value FROM system_settings WHERE key='ivr_dialin_number';"

# What dialplan expects
grep -n 'destination_number' ~/pas-engine/pas-backend/config/freeswitch/pas_ivr.xml | head -5
```

| Cause | Fix |
|-------|-----|
| Softphone dials **7070**, dialplan is **9090** (or reverse) | Dial the configured number **or** Settings → IVR → set number → save (rewrites dialplan + `reloadxml`) |
| Softphone not registered | Check softphone reg; `fs_cli` sofia reg list |
| FreeSWITCH down | `docker compose up -d freeswitch` |
| Wrong SIP server IP | Softphone registrar = Pi LAN IP, port **5060** |
| Redeployed `pas_ivr.xml` from git overwrote custom number | Re-apply IVR number in Settings |
| **Number set in the wizard / Settings, DB updated, file updated, `reloadxml` says +OK — but calls still only reach the OLD number** | **Pre-v1.3.1 bug.** See §4.4. Immediate fix: `docker restart pas-freeswitch` |

### 4.4 IVR number changes have no effect (pre-v1.3.1)

**Symptom:** the wizard (or Settings → IVR) accepts the new number. The DB has it. The dialplan
file on the host has it. `reloadxml` returns `+OK`. And calls **still only connect on the old
number (9090)**.

**Cause:** docker-compose bind-mounts the dialplan as a **single file**:

```yaml
- ../config/freeswitch/pas_ivr.xml:/usr/local/freeswitch/etc/.../00_pas_ivr.xml
```

A single-file bind mount binds the **inode**, not the path. The API wrote the file "atomically"
(temp file + `os.replace`), which renames a **new inode** over the path. The host now has the new
number; the container is still bound to the **old inode** and serves the old number forever.
`reloadxml` faithfully reloads the stale content and reports success — so every indicator says it
worked.

**Fix (v1.3.1):** the API truncates and rewrites the *same* inode. Do not "improve" it back into a
temp-file + rename.

**Field workaround on an already-shipped unit** — the container re-resolves its bind mounts on
start, so it picks up the file that is already on disk:

```bash
docker restart pas-freeswitch
sleep 20
# confirm the container now sees the right number:
docker exec pas-freeswitch grep -o 'expression="\^[0-9]*\$"' \
  /usr/local/freeswitch/etc/freeswitch/dialplan/default/00_pas_ivr.xml
```

**Verify host and container agree** (they will disagree if you hit this bug):

```bash
grep -o 'expression="\^[0-9]*\$"' ~/pas-engine/pas-backend/config/freeswitch/pas_ivr.xml
docker exec pas-freeswitch grep -o 'expression="\^[0-9]*\$"' \
  /usr/local/freeswitch/etc/freeswitch/dialplan/default/00_pas_ivr.xml
```

---

### 4.2 Softphone cannot register

```bash
docker exec pas-freeswitch fs_cli -x "sofia status profile internal"
docker logs pas-freeswitch 2>&1 | tail -50
```

| Cause | Fix |
|-------|-----|
| Password mismatch | Directory user password = FreeSWITCH `default_password` (often `1234`) |
| ACL / network | Same LAN; UDP 5060 open |
| Profile not RUNNING | Restart FreeSWITCH container |

### 4.3 Call connects then immediate hangup

```bash
docker logs pas-freeswitch 2>&1 | grep -E 'Processing|Hangup|CRIT' | tail -40
```

Check for dialplan errors after a bad XML edit → restore `pas_ivr.xml` and `reloadxml`.

---

## 5. IVR audio prompts

### 5.1 Welcome silent / no speech after answer

```bash
ls -lh ~/pas-engine/pas-backend/config/freeswitch/sounds/custom/
docker exec pas-freeswitch ls -lh /usr/share/freeswitch/sounds/custom/
```

| Cause | Fix |
|-------|-----|
| WAVs missing (rsync `--delete` wiped gitignored files) | Regenerate prompts (below) |
| Mount wrong path | Compose must mount host `sounds/custom` → container `/usr/share/freeswitch/sounds/custom` |
| Zero-byte files | Re-generate |

**Regenerate all English IVR prompts:**

```bash
cd ~/pas-engine/pas-backend && source venv/bin/activate
# ensure Piper models + env (see §6)
python3 - <<'PY'
import shutil
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(".env")
from app.tts_service import generate_voice, get_local_path
SOUNDS = Path("config/freeswitch/sounds/custom")
prompts = {
  "welcome": "Welcome to the Public Announcement System. Please enter your four digit PIN.",
  "zone_selection": "Please enter the zone number you wish to address.",
  "action_menu": "Press one to record an announcement. Press two for a live broadcast.",
  "recording_prompt": "Please record your announcement after the beep. Press hash when you are finished.",
  "confirmation": "To confirm and broadcast your announcement, press 1. To record again, press 2.",
  "invalid_pin": "The PIN you entered is invalid. Please try again.",
  "invalid_zone": "The zone number you entered is invalid. Please try again.",
  "goodbye": "Thank you for using the Public Announcement System. Goodbye.",
  "broadcast_start": "Live broadcast is starting. Speak after the tone. Press hash to end.",
  "max_retries": "Maximum attempts exceeded. Goodbye.",
  "invalid_choice": "Invalid choice. Please try again.",
}
for st, text in prompts.items():
    r = generate_voice(text=text, voice_profile="female_en", format_type="ivr", use_cache=False)
    assert r["status"]=="success", r
    shutil.copyfile(get_local_path(r["cache_key"]), SOUNDS/f"{st}.wav")
    print(st, "ok")
PY
```

### 5.2 Invalid PIN / zone not spoken

Same as missing WAVs for `invalid_pin.wav` / `invalid_zone.wav` — regenerate.

---

## 6. TTS & voice quality

### 6.1 English sounds like garbage / stutter / wrong language

| Cause | Fix |
|-------|-----|
| Hindi Piper model used for English text | Set `PIPER_MODEL_en_IN_NeerjaNeural=en_US-lessac-medium.onnx` (never `hi_IN-priyamvada` for English) |
| Corrupt / empty `.onnx` or `.onnx.json` | Delete empty files; `bash scripts/download_piper_voices.sh models/piper` |

### 6.2 Too robotic

Use **lessac** not **amy** for English (`PIPER_DEFAULT_MODEL=en_US-lessac-medium.onnx`), regenerate WAVs.

### 6.3 Too fast for listeners

```bash
# in pas-backend/.env
PIPER_LENGTH_SCALE_EN=1.25   # raise toward 1.35 for slower
PIPER_SENTENCE_SILENCE_EN=0.35
```

Then `pm2 restart pas-api` and regenerate prompts.

### 6.4 Falls back to eSpeak (very robotic)

```bash
source venv/bin/activate
which piper
ls -lh models/piper/en_US-lessac-medium.onnx*
echo 'test' | piper --model models/piper/en_US-lessac-medium.onnx --output_file /tmp/t.wav
```

Install: `pip install piper-tts` in venv; fix model files; check `PIPER_BIN=piper` on PATH for PM2 (use venv).

### 6.5 “Generated but cache save failed”

`RECORDINGS_DIR` must be a host path the user owns, e.g.  
`/home/ads/pas-engine/pas-backend/recordings` — not container-only `/shared/recordings` when API runs under PM2.

---

## 7. Record confirm, goodbye & hangup

### 7.1 After confirmation, no goodbye; must hang up manually

**Expected (v1.2+):** `pas_confirm.lua` transfers to `pas_record_done` → play `goodbye.wav` → hangup.

```bash
grep -n pas_record_done ~/pas-engine/pas-backend/config/freeswitch/pas_ivr.xml
grep -n transfer ~/pas-engine/pas-backend/config/freeswitch/scripts/pas_confirm.lua
docker exec pas-freeswitch fs_cli -x "reloadxml"
```

| Cause | Fix |
|-------|-----|
| Old `pas_confirm.lua` (hangup deep in execute_extension) | Deploy current scripts; `reloadxml` not enough for Lua path if file old — ensure bind-mount script updated |
| Confirmation prompt never asked for 1/2 | Regenerate confirmation text: “press 1 … press 2 …” |
| User pressed **2** (re-record) | Intended — recording restarts, no goodbye yet |
| Call was during Pi reboot / overload | Retry when load normal |

### 7.2 Confirmation key mapping

| Digit | Action |
|-------|--------|
| **1** | Confirm and broadcast, then goodbye |
| **2** | Re-record |
| Timeout / other | Treated as confirm (broadcast + goodbye) |

---

## 8. Amplifier & live / recorded broadcast

### 8.1 No sound on PA / amp does not answer

```bash
docker exec pas-freeswitch fs_cli -x "sofia status profile internal reg" | grep -A6 1004
# Direct test call to amp extension
docker exec pas-freeswitch fs_cli -x "originate user/1004 &playback(/usr/share/freeswitch/sounds/custom/welcome.wav)"
```

| Cause | Fix |
|-------|-----|
| Amp not registered | Check amp SIP config: registrar = Pi IP, ext/password match FreeSWITCH user |
| After cold power-on, amp registered but no auto-answer | **Restart pjsua / amp SIP app on the amp board** after audio subsystem ready |
| Zone has wrong `sip_extension` | Dashboard → Zones → set amplifier SIP extension (e.g. 1004) |
| Codec re-INVITE issues | IVR uses G.711 lock; ensure amp supports PCMA/PCMU |

### 8.2 Live broadcast drops after ~10 seconds

Historically: FreeSWITCH **session timers** → re-INVITE → BYE.  
**Fix (baked into custom FreeSWITCH image):** `enable-timer=false` in internal profile.  
If using an old image, rebuild/redeploy FreeSWITCH from `docker/Dockerfile.freeswitch`.

### 8.3 Recorded path: confirm ok but amp silent

```bash
# Recording file exists?
ls -lt ~/pas-engine/pas-backend/recordings/ann_*.wav | head
docker logs pas-freeswitch 2>&1 | grep -iE 'Broadcasting|originate|amp' | tail -20
```

| Cause | Fix |
|-------|-----|
| `pas_amp_ext` empty | Zone verify must return `sip_extension` |
| Recording path wrong | Must match `/shared/recordings` inside FS and host mount |
| Amp auto-answer issue | Same as §8.1 board restart |

---

## 9. SSH unreachable after flash

### 9.1 Port 22 closed, PAS may still run

**A — Console (keyboard + HDMI)**

```bash
sudo bash /home/ads/pas-engine/deploy/factory/fix-ssh.sh
# or
sudo ssh-keygen -A
sudo systemctl enable --now ssh
ss -lntp | grep :22
```

**B — SD on Mac (boot partition only)**

```bash
touch /Volumes/bootfs/ssh
# eject card, boot Pi
```

**C — Prefer flash script that forces SSH**

```bash
bash deploy/factory/flash-golden-with-ssh.sh ~/releases/pas-engine-pi5-vX.Y.Z.img.xz /dev/diskN
```

**D — Host key changed**

```bash
ssh-keygen -R <pi-ip>
```

Golden **v1.2+** seals with SSH on and identity firstboot **off** by default (avoids the broken key-regen path).

---

## 10. Setup wizard & settings

### 10.1 Wizard does not appear

```bash
docker exec -i pas-postgres psql -U pas_admin -d pas_engine -c \
  "SELECT key,value FROM system_settings WHERE key='setup_complete';"
```

| Cause | Fix |
|-------|-----|
| `setup_complete=true` | Set to `false` for factory-like wizard, or complete settings manually |
| Old dashboard build | Rebuild dashboard after SetupWizard was added |

```sql
UPDATE system_settings SET value='false', updated_at=NOW() WHERE key='setup_complete';
```

### 10.2 IVR number change not heard

Settings PUT rewrites `pas_ivr.xml` and ESL `reloadxml`. If reload fails, restart FreeSWITCH:

```bash
docker restart pas-freeswitch
```

### 10.3 NTP apply fails

```bash
ls -l /usr/local/sbin/pas-set-ntp.sh
sudo /usr/local/sbin/pas-set-ntp.sh pool.ntp.org
timedatectl status
```

Install helper: `sudo bash deploy/install-pas-boot.sh` (installs NTP sudoers + script).

---

## 11. GPIO LEDs

**First: are ALL the LEDs dead, or just one?** The heartbeat LED (BCM 17) blinks constantly
whenever the daemon has real GPIO. If *that* one is dark, it is not a call-path problem — the
daemon has no GPIO at all and nothing will ever light.

| Cause | Fix |
|-------|-----|
| **MOCK mode (pre-v1.3.1: silent)** | `led_controller` falls back to a fake LED when it cannot import `gpiozero`. It then reports `online` in PM2 with zero restarts and lights nothing. **This shipped on v1.3.0.** See below. |
| No hardware wired | Expected dark; software still runs |
| pas-led down | `pm2 restart pas-led` |
| UDP not received | LED listens **127.0.0.1:8081** only |

### 11.1 Bisect it — is the trigger arriving, or is the GPIO dead?

```bash
# does the daemon receive the message? (this is the whole FreeSWITCH -> API -> UDP chain)
echo -n 'CALL:RINGING' | nc -u -w1 127.0.0.1 8081
sleep 1; cat /tmp/pas_led_state.json
curl -s "localhost:8000/api/dashboard/led-trigger?msg=CALL:AUTH"
sleep 1; cat /tmp/pas_led_state.json
```

- **`call_state` changes but no LED lights** → the pipeline is fine; GPIO is dead. Almost always MOCK mode.
- **`"mock": true` in that file** → confirmed (v1.3.1+ reports it; older builds do not).
- **`call_state` never changes** → the trigger is not arriving; check `pm2 logs pas-api` and the Lua.

### 11.2 MOCK mode — the fix

`led_controller.py` imports nothing but the stdlib plus `gpiozero`. `gpiozero` is an **apt**
package, and **a venv built from `requirements.txt` cannot see it** — so running pas-led under the
venv guarantees MOCK mode. (It is not in `requirements.txt` on purpose: it will not install on a
dev Mac.)

```bash
sudo apt-get install -y python3-gpiozero python3-lgpio
python3 -c "import gpiozero, lgpio; print('GPIO OK')"

# pas-led must run under the SYSTEM python3, not the venv:
grep -n "interpreter" ~/pas-engine/ecosystem.config.js      # pas-led -> 'python3'
pm2 delete pas-led
pm2 start ~/pas-engine/ecosystem.config.js --only pas-led
pm2 save
pm2 logs pas-led --lines 10 --nostream                      # must NOT say "MOCK MODE"
```

The heartbeat LED should start blinking immediately. Then:

```bash
echo -n 'CALL:RINGING' | nc -u -w1 127.0.0.1 8081   # call LED blinks 250ms
```

Also confirm the user is in the `gpio` group (`groups`), otherwise `LED()` raises at construction
and the daemon degrades to MOCK anyway.

**Wiring (BCM):** 17 heartbeat · 27 readiness · 22 call · 23 broadcast · common GND.  
Each LED needs a series resistor (330Ω–1kΩ).

---

## 12. Email alerts

| Cause | Fix |
|-------|-----|
| Gmail rejects password | Use **App Password** (2FA account), not normal password |
| Port 587 blocked | Outbound SMTP must be allowed on site network |
| Alerts disabled | Settings → enable email alerts → Save → Send Test |

```bash
TOKEN=...  # from /api/auth/login
curl -s -X POST localhost:8000/api/settings/alerts/test-email \
  -H "Authorization: Bearer $TOKEN"
```

---

## 13. NTP

```bash
timedatectl status
chronyc tracking 2>/dev/null || true
sudo /usr/local/sbin/pas-set-ntp.sh pool.ntp.org
```

Wrong clock breaks JWT expiry and TLS if used later — fix NTP early on site install.

---

## 13b. Device IP address change (Hercules)

The technician sends a line of text over **UDP 8082** from Hercules; the Pi validates it, applies
it via NetworkManager, and restarts the interface. **The change is never committed outright** — it
arms a revert timer, and the old address comes back unless someone confirms.

> **Read this before panicking about a "lost" unit:** a wrong address cannot strand the box. It
> self-reverts within the confirmation window (default 120s, max 900s). Wait it out first.

### 13b.0 Sixty-second triage

```bash
pm2 status | grep pas-ipcfg                      # must be online
ss -lunp | grep 8082                             # must be listening on 0.0.0.0
sudo /usr/local/sbin/pas-set-ip.sh status        # live iface/address/gateway, staged?
docker exec -i pas-postgres psql -U pas_admin -d pas_engine -tAc \
  "SELECT count(*) FROM system_settings WHERE key='ip_config_secret';"   # 1 = secret set
pm2 logs pas-ipcfg --lines 40 --nostream
```

From any machine on the same LAN (`scripts/pas-ipcmd.py` speaks the same protocol as Hercules):

```bash
export PAS_IP_SECRET='<the site secret>'
./scripts/pas-ipcmd.py -H <pi-ip> ping        # -> PONG <hostname> <ip>
./scripts/pas-ipcmd.py --broadcast ping       # if you don't know the address (same LAN only)
```

### 13b.1 Hercules gets no reply at all

| Cause | Fix |
|-------|-----|
| **Not on the same LAN** | The single most common cause. Hercules must be able to route to the Pi. Broadcast (`255.255.255.255`) **never crosses a router**. A remote office cannot reach the unit without a VPN into the station network. |
| `pas-ipcfg` not running | `pm2 start ecosystem.config.js --only pas-ipcfg` then **`pm2 save`** |
| Not listening | `ss -lunp \| grep 8082`. If a second copy is running, the newer one fails to bind on purpose — two daemons would mean two revert timers. `pm2 delete pas-ipcfg` and start one. |
| Firewall on the technician's laptop | The reply may be dropped. See 13b.3. |

### 13b.2 Commands are refused

| Reply | Cause | Fix |
|-------|-------|-----|
| `no shared secret is configured` | **Normal on a new unit** — it ships fail-closed | Dashboard → **Settings → Network** → set the Shared Secret. It can't be set from Hercules (you'd need the secret to set the secret). |
| `bad secret` | Typo / wrong secret | Re-check. 5 bad tries locks that source IP out for 60s. |
| `too many failed attempts` | Lockout | Wait 60s. |
| `gateway X is not inside Y` | Gateway outside the new subnet | The Pi could never reach it — pick a gateway inside the subnet. |
| `X is already in use on this network` | **ARP probe found a live host** | Pick a free address. This check saved you a very hard-to-debug duplicate-IP fault. |
| `is the network/broadcast address` | e.g. `.0` or `.255` on a /24 | Pick a host address. |
| `helper not installed` / sudo failure | Missing privileged helper | See DEPLOYMENT §7b: install `pas-set-ip.sh` root-owned 755 + `/etc/sudoers.d/pas-ip`. |
| `a change is already pending` | Unconfirmed change in flight | `CONFIRM` or `REVERT` first. |

### 13b.3 "It applied but I saw no confirmation"

**This is expected.** After `SETIP` you get an **`ACCEPTED`** reply from the *old* address — that
one carries the countdown and the instructions, and it is the only reply guaranteed to arrive. A
second `APPLIED` reply is sent from the **new** address; a stateful firewall on the technician's
laptop may silently drop it, because it comes from an address they never sent to.

So: **`ACCEPTED` is your confirmation that it is applying.** Then retarget Hercules at the new
address and `CONFIRM`.

### 13b.4 The unit is unreachable after a change

Work down this list — do not reach for a monitor until step 3.

1. **Wait out the window.** No confirmation → it reverts to the old address by itself (≤ 900s).
   Then ping the *old* address.
2. **Was the wrong interface reconfigured?** On a Pi that is also on Wi-Fi, `wlan0` holds the
   default route and gets picked. Set `PAS_NET_IFACE: 'eth0'` in `ecosystem.config.js`
   (it is passed to the helper as an **argument** — `sudo` strips environment variables, so an
   exported var would silently do nothing).
3. **Console recovery** (keyboard + HDMI):

```bash
sudo nmcli connection up "Wired connection 1"   # or: netplan-eth0
sudo nmcli connection delete pas-pending
sudo rm -f /var/lib/pas/ip-net-backup /var/lib/pas/ip-pending.json
```

### 13b.5 The address did not survive a reboot

| Cause | Fix |
|-------|-----|
| Never confirmed | An unconfirmed change is **designed** not to persist. The old profile keeps `autoconnect=yes` until `CONFIRM`, so a power cut lands you back on the old address. Re-apply and confirm. |
| `pas-ipcfg` missing from the PM2 boot list | `pm2 save` was never run. Check: `python3 -c "import json;print([p['name'] for p in json.load(open('$HOME/.pm2/dump.pm2'))])"` — `pas-ipcfg` must be there. |

### 13b.6 What "confirmed" looks like

```bash
nmcli -t -f NAME,DEVICE connection show --active | grep eth0   # -> pas-net:eth0
nmcli -t -f connection.autoconnect connection show pas-net     # -> yes
ls /var/lib/pas/ip-pending.json                                # must NOT exist
```

The original profile (`netplan-eth0` / `Wired connection 1`) is **kept but stood down**
(`autoconnect=no`) as a fallback — it is not deleted.

---

## 14. Disk & storage

```bash
df -h /
du -sh ~/pas-engine/pas-backend/recordings ~/pas-engine/pas-backend/models 2>/dev/null
docker system df
```

| Cause | Fix |
|-------|-----|
| Disk full | Prune old recordings; `docker system prune` (careful); remove old images |
| Mac capture fails mid-xz | Free space; delete old `.img` after compress; delete obsolete release xz |

---

## 15. FreeSWITCH container

### 15.1 Crash-loop / “device busy”

**Do not** bind-mount `vars.xml`, `default.xml`, or `internal.xml` — image entrypoint `sed -i` fails.  
Those files are **baked** via `docker/Dockerfile.freeswitch`.

```bash
cd ~/pas-engine/pas-backend/docker
docker compose up -d --build freeswitch
docker logs pas-freeswitch 2>&1 | tail -80
```

### 15.2 Dialplan changes not applied

```bash
docker exec pas-freeswitch fs_cli -x "reloadxml"
# confirm mount
docker exec pas-freeswitch head -20 /usr/local/freeswitch/etc/freeswitch/dialplan/default/00_pas_ivr.xml
```

### 15.3 ESL listener crash-loop

Listener must use **127.0.0.1** for FreeSWITCH ESL (loopback ACL). Compose sets this for `pas-ivr-listener`.

---

## 16. Factory & golden image

| Issue | Fix |
|-------|-----|
| prepare-golden: dashboard missing | Build Next standalone + copy `public` & `.next/static` |
| Capture “Operation not permitted” on Mac | Use **Terminal.app** with Full Disk Access + `sudo dd` on `/dev/rdiskN` |
| xz OOM / disk full | Ensure free space > size of `.xz` while `.img` still present; use `xz -k` then delete `.img` |
| Flashed unit wrong IVR number | Re-seal dialplan before prepare-golden |
| Clone lost IVR WAVs | Always regenerate WAVs before prepare-golden; never rsync `--delete` without excluding `sounds/custom` and `models` |

### 16.1 prepare-golden REFUSES to seal (v1.3.0+)

Factory mode now aborts rather than build an image that is quietly wrong. Each ✗ below would
otherwise have been cloned onto **every unit off the line**, and none of them is visible until a
customer already has the box.

| Abort | Why it matters | Fix |
|-------|----------------|-----|
| `ip_config_secret IS SET` | Every unit would ship the **same** secret — one leaked device and anyone on any station's switch could re-address the entire fleet | The seal clears it; if the check still fires, Postgres was unreachable during step 6 |
| `zones / passkeys / announcement_logs has N rows` | The lab's **officer PINs**, zone/SIP config and call logs (with names) would land on customer hardware | The seal truncates them; investigate why it didn't |
| `N recorded announcement WAV(s) would ship` | Real recorded voices inside the image | Seal deletes `pas-backend/recordings/*.wav` |
| `a static pas-net/pas-pending profile would be cloned` | Every unit boots on the **same hard-coded IP** — guaranteed conflicts, no DHCP fallback | Seal deletes them; units ship on DHCP |
| `a Wi-Fi profile would ship in the image` | NetworkManager stores the SSID **and PSK in plaintext** — your Wi-Fi password on every customer device | Seal deletes it. `PAS_KEEP_WIFI=1` only if you truly mean it |
| `these apps will NOT start after a reboot` | An app added to `ecosystem.config.js` after `pas-api` existed never got started, so `pm2 save` wrote a short boot list. The unit passes QA and loses the service at the first power cycle | Seal now starts the whole ecosystem then verifies the dump |

Traceability: pass the commit in — `sudo PAS_COMMIT=$(git rev-parse --short HEAD) bash deploy/factory/prepare-golden.sh`. It lands in `/etc/pas-release`.

### 16.2 Shrinking on a Mac via Multipass — three traps

All three have cost a release. See [deploy/factory/README.md](deploy/factory/README.md) for detail.

| Trap | Symptom | Fix |
|------|---------|-----|
| PiShrink **copies** the image when given an output filename | Needs another ~30 GB; dies on a tight disk | Rename to the final `-shrunk.img` name first, pass **one** argument → shrinks in place |
| Capture owned by **root** | `cp: cannot open …: Permission denied` inside the VM (Multipass maps the *host user*, so root-owned files appear as `nobody`) | `capture-image.sh` now chowns to `$SUDO_USER` |
| `pishrink.sh: ERROR … xz failed with rc 0` | **This is a lie — rc 0 is success.** The sshfs mount cannot `chmod` (`EOVERFLOW`), so xz writes a perfect archive then fails setting its mode. The artifact lands owned by guest uid 1000, mode 0600 — unreadable on the Mac | `sudo chown $(id -un):staff <file> && sudo chmod 644 <file>` |

**Never ship an archive that has not passed `xz -t`.** PiShrink has lied to us; that check is the
only thing between it and a production line flashing corrupt cards.

```bash
xz -t ~/releases/pas-engine-pi5-vX.Y.Z-shrunk.img.xz && echo "SAFE TO SHIP"
```

**Field update (keep site DB):**

```bash
# deliver new code, then:
sudo bash ~/pas-engine/deploy/factory/update-appliance.sh
```

**Full reflash:** wipes Postgres unless you dumped first:

```bash
docker exec pas-postgres pg_dump -U pas_admin pas_engine > backup.sql
```

---

## 17. Useful one-liners

```bash
# Health snapshot
pm2 jlist | python3 -c "import sys,json; print([(a['name'],a['pm2_env']['status']) for a in json.load(sys.stdin)])"
curl -s localhost:8000/health | python3 -m json.tool

# Who is registered on SIP
docker exec pas-freeswitch fs_cli -x "sofia status profile internal reg"

# Last FreeSWITCH call path
docker logs pas-freeswitch 2>&1 | grep 'Processing' | tail -20

# Reload IVR after file edit
docker exec pas-freeswitch fs_cli -x "reloadxml"

# Restart everything host-side
pm2 restart all
cd ~/pas-engine/pas-backend/docker && docker compose restart
```

---

## 18. Escalation data to collect

If still broken after this guide, capture:

1. `cat /etc/pas-release`  
2. `pm2 status` + `pm2 logs pas-api --lines 100 --nostream`  
3. `docker compose ps` + `docker logs pas-freeswitch --tail 100`  
4. `curl -s localhost:8000/health`  
5. Softphone: dialed number, SIP server IP, error text  
6. Amp: registered? extension?  
7. Approximate time of failure (for log correlation)

---

## 19. Version notes (known product fixes)

| Version / era | Fix included |
|---------------|--------------|
| Live broadcast session timers | Disabled in FS image (`enable-timer=false`) |
| Live end thank-you | `pas_live_end` + `#` bind |
| Record goodbye hangup | `pas_record_done` transfer (v1.2) |
| English TTS clarity | lessac + length-scale 1.25 (v1.2) |
| SSH after flash | prepare-golden keeps SSH; flash-with-ssh script |
| Settings / wizard / pas-boot | Phase 1–2 appliance features |
| **Device IP change (Hercules)** | **v1.3.0** — `pas-ipcfg` on UDP 8082, confirm-or-revert, ARP duplicate check, Settings → Network |
| **FreeSWITCH logs actually populate** | **v1.3.0** — pas-api subscribes to the ESL event stream itself. Before this the filter *could not* fill: the buffer lives in pas-api, the ESL listener lives in another container |
| **`?source=all` returned nothing** | **v1.3.0** — no branch matched the literal `"all"` |
| **MinIO removed** | **v1.3.0** — never deployed. Dead health tile, dead log filter, and a storage monitor that dialled a nonexistent host every 15 min |
| **Golden image no longer ships lab data** | **v1.3.0** — seal wipes officer PINs, zones, call logs, recordings, Wi-Fi credentials, and the IP secret; aborts if any survive |

---

*Keep this document updated when new field failures are found and fixed.*
