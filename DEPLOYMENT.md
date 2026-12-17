# Deploying PAS Engine on a Raspberry Pi 5 (Debian, 4GB)

This runbook deploys the full PAS Engine on a single Raspberry Pi 5 (4GB RAM, 64-bit
Debian / Raspberry Pi OS Lite, ARM64).

## Architecture

| Component | Runtime | Port | Managed by |
|---|---|---|---|
| PostgreSQL, Redis, FreeSWITCH, IVR ESL listener | Docker | 5432 / 6379 / 5060+8021 / host-net | `docker compose` |
| FastAPI API (`app.main`) | host venv | 8000 | PM2 `pas-api` |
| Next.js dashboard (standalone) | host Node | 3000 | PM2 `pas-dashboard` |
| LED GPIO daemon (`led_controller.py`) | host **system** python3 | UDP 8081 | PM2 `pas-led` |
| IP-config daemon (`ip_config_listener.py`) | host venv | UDP 127.0.0.1:8082 | PM2 `pas-ipcfg` |

- The API, dashboard, LED and IP-config daemons run **on the host** (the LED daemon needs
  `/dev/gpiomem`, which Docker can't reach). Only the four infra services run in Docker.
- Same-host wiring: `DB_HOST=localhost`, `FS_ESL_HOST=localhost` (Postgres publishes
  5432; FreeSWITCH + the ESL listener use host networking).
- **Leave `NEXT_PUBLIC_API_URL` unset.** When unset, the dashboard targets whichever host you
  browsed it from, on port 8000 (see `pas-dashboard/lib/api.ts`), so the appliance works on any
  LAN IP with no rebuild. Only set it — at **build time**, it is inlined — if the API lives on a
  different host than the dashboard. Setting it to `http://localhost:8000` breaks access from
  every machine except the Pi itself.

---

## 0. OS prep

Use Raspberry Pi OS Lite (64-bit) / Debian Bookworm arm64, headless. Then add a swap
safety net — the on-Pi Next.js build and broadcast/TTS bursts can briefly exceed RAM:

```bash
# zram (preferred) — compressed RAM-backed swap
sudo apt install -y zram-tools
echo -e "ALGO=zstd\nPERCENT=50" | sudo tee /etc/default/zramswap
sudo systemctl restart zramswap

# …or a 2GB disk swapfile instead:
# sudo dphys-swapfile swapoff; echo "CONF_SWAPSIZE=2048" | sudo tee /etc/dphys-swapfile; \
#   sudo dphys-swapfile setup && sudo dphys-swapfile swapon
```

Confirm `/dev/gpiomem` exists (`ls -l /dev/gpiomem`).

---

## 1. Install system packages

The host API runs outside Docker, so the host needs the same native libs as
`pas-backend/docker/Dockerfile.api`, plus the Pi 5 GPIO backend:

```bash
sudo apt update && sudo apt install -y \
  git python3-venv python3-dev build-essential gcc \
  libpq-dev libssl-dev libffi-dev ffmpeg \
  gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly \
  python3-gpiozero python3-lgpio   # Pi 5 GPIO for pas-led (runs under SYSTEM python3, not the venv)
```

Node.js 20 LTS + PM2:

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
sudo npm install -g pm2
```

Docker Engine + compose plugin:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"   # log out / back in for this to take effect
```

---

## 2. Clone & configure

```bash
git clone <your-repo-url> pas-engine
cd pas-engine

cp pas-backend/.env.example pas-backend/.env
mkdir -p pas-backend/recordings
```

Edit `pas-backend/.env` for a single-Pi host deployment:

- `DB_HOST=localhost`, `DB_PORT=5432` (keep DB_NAME/USER/PASSWORD matching the compose file).
  The example ships `DB_HOST=postgres`, which is only correct inside a Docker bridge network.
- `FS_ESL_HOST=localhost`, `FS_ESL_PORT=8021`, `FS_ESL_PASSWORD=ClueCon`
- `SECRET_KEY=<a long random string>`
- **TTS is local Piper, not Azure.** Keep `TTS_ENGINE=piper` and set `PIPER_MODEL_DIR` to the
  absolute path of `pas-backend/models/piper`. eSpeak NG is the fallback. The `AZURE_SPEECH_*`
  keys are only read when `TTS_ENGINE=azure`; leave them alone otherwise.
- **`RECORDINGS_DIR` must be an absolute host path the run-user owns**, e.g.
  `/home/<user>/pas-engine/pas-backend/recordings`. The shipped default `/shared/recordings` is a
  *container* path; on a host/PM2 deploy the user cannot create it and TTS fails with
  "Generated but cache save failed".
- **Alerts are SNMP traps** (email/SMTP was removed). `pysnmp-lextudio` is in `requirements.txt`, so
  `SNMP_MOCK_MODE` defaults to sending for real. The live NMS host / port / version / community are
  edited from the dashboard (**Settings → Alerts**) and stored in `system_settings`; nothing is sent
  until SNMP is enabled there and an NMS host is set. For production, set `PAS_ENTERPRISE_PEN` to
  Autometers' real IANA enterprise number (the default `99999` is a placeholder).

> Change the default DB password in both `pas-backend/.env` and
> `pas-backend/docker/docker-compose.yml` before any non-lab deployment.

---

## 3. Bring up infrastructure (Docker)

```bash
cd pas-backend/docker
docker compose up -d
docker compose ps      # all four should be Up
docker stats --no-stream   # confirm each container is under its mem_limit
```

- Postgres auto-loads `pas-backend/migrations/schema.sql` on **first** start (creates the
  tables, including `system_settings`). If you ever need to re-init, remove the `pgdata` volume first.
  - On a **fresh** Pi you therefore do **not** need to run `migrations/006_system_settings.sql`.
  - On an **existing** Pi (a `pgdata` volume already exists), apply it once:
    `sudo docker exec -i pas-postgres psql -U pas_admin -d pas_engine < pas-backend/migrations/006_system_settings.sql`
- **FreeSWITCH is built, not pulled.** Compose `build`s `docker/Dockerfile.freeswitch`, a derived
  image from the ARM64-compatible `bytedesk/freeswitch` base with three sed-conflicting config
  files baked in (`vars.xml`, `default.xml`, `internal.xml` — they cannot be bind-mounted; the
  image entrypoint runs `sed -i` on them and crash-loops). Its config root is
  `/usr/local/freeswitch/etc/freeswitch`, **not** `/etc/freeswitch`. See `HANDOFF.md`.

---

## 4. Backend venv + admin bootstrap

```bash
cd pas-backend
python3 -m venv venv
source venv/bin/activate
pip install -U pip wheel
pip install -r requirements.txt          # arm64 wheels resolve here; verify no build errors

python scripts/create_admin.py           # creates clients(id=1) + super_admin / super_secret_password

# IVR prompt audio is NOT in the repo (*.wav is gitignored) — generate it, or the IVR
# answers and then plays silence:
bash scripts/download_piper_voices.sh    # fetch the *.onnx voice models
python scripts/generate_ivr_prompts.py   # render the prompt WAVs into config/freeswitch/sounds/custom
deactivate
```

> **Change the `super_admin` password after first login.**

> **A fresh database has no PINs and no zones.** `create_admin.py` seeds only `clients(id=1)` and
> the dashboard login. Before you can walk the IVR (PIN → zone → record), create a **user/PIN** on
> the Users tab and a **zone** on the Zones tab. A zone's *Amplifier SIP Extension* is what the
> broadcast bridges to.

---

## 5. Build the dashboard (on the Pi)

```bash
cd ../pas-dashboard
npm ci
NODE_OPTIONS=--max-old-space-size=768 npm run build   # memory cap avoids OOM on 4GB

# Stage static assets into the standalone output (required for output:'standalone')
cp -r public .next/standalone/
cp -r .next/static .next/standalone/.next/
```

Leave `NEXT_PUBLIC_API_URL` **unset** for a single-Pi deployment — the dashboard then auto-targets
the host you browse it from, so it works on any LAN IP. Only if the API runs on a *different* host
should you set `NEXT_PUBLIC_API_URL=http://<host>:8000` **before** `npm run build` (it is inlined
at build time).

---

## 6. Start host processes with PM2

From the repo root:

```bash
cd ..
pm2 start ecosystem.config.js
pm2 save
pm2 startup        # run the command it prints, to start PM2 on boot
pm2 status         # pas-api, pas-dashboard, pas-led, pas-ipcfg should be 'online'
```

(Alternative for the LED daemon via systemd instead of PM2: edit the paths/user in
`deploy/pas-led.service`, then `sudo cp` it to `/etc/systemd/system/` and
`sudo systemctl enable --now pas-led`. Don't run it under both managers.)

The LED daemon must run as a user in the `gpio` group: `sudo usermod -aG gpio "$USER"`.
Pins used: 17 (heartbeat), 27 (readiness), 22 (call), 23 (broadcast). Without
`gpiozero`/`lgpio` it auto-falls back to MOCK mode (logs only, no hardware).

---

## 6b. Boot reliability (appliance — Phase 2)

After a power cut or reboot the Pi must bring itself up **without SSH**. Install the
ordered boot unit once (factory line or first lab setup):

```bash
cd ~/pas-engine   # or your PAS_ROOT
# Ensure docker compose images already exist (first time only):
#   cd pas-backend/docker && docker compose up -d --build && cd ../..
# Ensure PM2 has a saved process list:
#   pm2 start ecosystem.config.js && pm2 save

sudo bash deploy/install-pas-boot.sh
```

What this does:

| Piece | Role |
|---|---|
| `/usr/local/sbin/pas-boot.sh` | Wait for Docker → `compose up -d` → wait Postgres → PM2 resurrect/start → soft-wait `/ready` |
| `pas-boot.service` | `oneshot` after `docker.service` + `network-online`, runs as `ads` with `docker` group |
| `/var/lib/pas/boot-status` | Last run state (`ok` / `failed`) |
| `/var/log/pas/boot.log` | Append-only boot log |

On install, **`pm2-ads` (from `pm2 startup`) is disabled** so only `pas-boot` owns
start order (Docker first, then API/dashboard). Re-enable `pm2-ads` only if you
remove `pas-boot`.

**Verify without rebooting:**

```bash
sudo systemctl restart pas-boot
systemctl status pas-boot --no-pager
cat /var/lib/pas/boot-status          # state=ok
curl -s localhost:8000/ready          # 200
pm2 status
docker compose -f pas-backend/docker/docker-compose.yml ps
```

**After a real reboot:** wait ~1–2 minutes, then the same checks. Logs:

```bash
journalctl -u pas-boot -b --no-pager
tail -50 /var/log/pas/boot.log
```

**Recovery if something failed:**

```bash
sudo systemctl start pas-boot          # re-run the orchestrator
# or step through manually:
docker compose -f pas-backend/docker/docker-compose.yml up -d
pm2 resurrect   # or: pm2 start ecosystem.config.js && pm2 save
```

`pas-boot` does **not** `docker compose build` at boot (slow / needs network). Factory
images and first lab bring-up must pre-build images once.

---

## 6c. Factory image (appliance — Phase 3)

Goal: **one flash per unit** on the production line. Full guide:
[deploy/factory/README.md](deploy/factory/README.md).

**Release / golden (engineering):**

```bash
# On a fully working Pi (DEPLOYMENT + §6b done), with latest tree at ~/pas-engine:
echo "1.1.0" > deploy/factory/VERSION          # bump per release
sudo bash deploy/factory/prepare-golden.sh    # seals image; setup wizard open for customer
sudo poweroff
# On imaging PC: capture SD → .img → xz  (see deploy/factory/capture-image.sh)
```

**Production line:** Raspberry Pi Imager → **Use custom** → `pas-engine-pi5-vX.Y.Z.img.xz`  
(same artifact for every unit of that release). No `git pull` on the line.

**Field update (keep DB / site config):** deliver new tree to the Pi, then:

```bash
sudo bash ~/pas-engine/deploy/factory/update-appliance.sh
cat /etc/pas-release
```

**Lab seal without resetting the wizard:**

```bash
sudo bash deploy/factory/prepare-golden.sh --lab
```

Version on a unit: `cat /etc/pas-release`.

---

## 7. NTP time-sync helper (one-time, privileged)

Required only for the dashboard's **Settings → Time Synchronization (NTP)** feature. The API runs
unprivileged, so changing the system time source goes through a single root-owned helper:

```bash
sudo install -o root -g root -m 755 deploy/pas-set-ntp.sh /usr/local/sbin/pas-set-ntp.sh
echo 'ads ALL=(root) NOPASSWD: /usr/local/sbin/pas-set-ntp.sh' | sudo tee /etc/sudoers.d/pas-ntp
sudo chmod 440 /etc/sudoers.d/pas-ntp
sudo visudo -c -f /etc/sudoers.d/pas-ntp     # must report "parsed OK"
```

- Replace `ads` with the actual user PM2 runs as.
- The helper **must stay root-owned and non-writable by that user**, otherwise it becomes a
  privilege-escalation path.
- It auto-detects `systemd-timesyncd` (the Raspberry Pi OS default) vs `chrony`, writes a config
  drop-in, and restarts the daemon. It validates the server argument and rejects anything that
  isn't a plain IP or hostname.
- Until this is installed, the dashboard still *saves* the NTP server but reports
  `applied: false` — it does not silently pretend to have worked.

---

## 7b. IP-address change helper (one-time, privileged)

Required for the dashboard's **Settings → Network** page. The change is driven entirely from the
dashboard — there is no external tool. The API and the `pas-ipcfg` daemon both run unprivileged, so
the actual interface change goes through one root-owned script (same shape as the NTP helper):

```bash
sudo install -o root -g root -m 755 deploy/pas-set-ip.sh /usr/local/sbin/pas-set-ip.sh
sudo install -d -o ads -g ads -m 755 /var/lib/pas          # pending-change state
sudo apt install -y iputils-arping                          # duplicate-address detection
echo 'ads ALL=(root) NOPASSWD: /usr/local/sbin/pas-set-ip.sh' | sudo tee /etc/sudoers.d/pas-ip
sudo chmod 440 /etc/sudoers.d/pas-ip
sudo visudo -c -f /etc/sudoers.d/pas-ip     # must report "parsed OK"
```

Start the `pas-ipcfg` daemon and — **critically** — persist it to PM2's boot list:

```bash
pm2 start ecosystem.config.js --only pas-ipcfg
pm2 save          # WITHOUT THIS the daemon does not come back after a reboot
```

`pm2 save` is easy to skip and the failure is silent: everything works until the first power
cycle, after which Settings → Network reports the service unreachable and nobody knows why. Verify
with `python3 -c "import json;print([p['name'] for p in json.load(open('$HOME/.pm2/dump.pm2'))])"` —
`pas-ipcfg` must be in that list. (`deploy/factory/update-appliance.sh` handles all of this.)

**No shared secret, no external tool.** `pas-ipcfg` binds `127.0.0.1` only and trusts loopback
callers (the same trust model as the LED daemon on 8081), so only the on-box API — driven by the
JWT-authenticated dashboard — can reach it. Nothing on the station switch can.

- Replace `ads` with the user PM2 (or the systemd unit) actually runs as.
- Requires **NetworkManager** — i.e. Raspberry Pi OS Bookworm or newer. It does not work on the
  older `dhcpcd`-based releases. Check with `nmcli device status`; if that command is missing, stop.
- **If the Pi is also on Wi-Fi, set `PAS_NET_IFACE=eth0`** (in `ecosystem.config.js` or the systemd
  unit). Otherwise the helper picks the interface holding the default route — which on a Wi-Fi-
  connected Pi is `wlan0`, so it would re-address the wrong interface. It is passed to the helper as
  an argument, not an environment variable, because `sudo`'s `env_reset` would silently drop it.
- Without `iputils-arping` the helper still works but skips duplicate-address detection, and it
  says so in its output rather than pretending it checked.
- Run **either** the PM2 `pas-ipcfg` app **or** the `deploy/pas-ipcfg.service` systemd unit, never
  both: two listeners means two revert timers fighting over one interface. The second one to start
  will fail to bind and say so.

### How a change is made safe

From **Settings → Network**, the admin enters an address/mask/gateway and clicks **Apply**. The
change does **not** commit: the Pi applies the address, restarts FreeSWITCH so SIP rebinds to it,
and arms a revert timer. The dashboard opens the new address in a new tab; the admin logs in there
and clicks **Keep This Address** before the timer expires. Everything else lands back on the old
address:

| What goes wrong | What happens |
| --- | --- |
| Admin never confirms | Timer expires, the old address comes back |
| Gateway unreachable | Self-check reverts early, no action needed |
| Address already in use | ARP probe refuses the change before it is applied |
| `pas-ipcfg` crashes mid-window | Pending state is on disk; on restart it reverts |
| Power cut mid-window | The old NM profile still has `autoconnect=yes`, so it just boots back onto it |

> **Zone amplifiers hard-code the Pi's IP.** After a *confirmed* change, each amp must be
> re-pointed at the new address (edit its pjsua `config.cfg` and restart it — see
> `deploy/amp/pas-set-registrar.sh`), or that zone goes silent. The cleaner alternative to changing
> the IP at all is a **DHCP reservation** on the station router.

---

## 8. Verification

```bash
# Infra
docker compose -f pas-backend/docker/docker-compose.yml ps
docker exec pas-postgres psql -U pas_admin -d pas_engine -c '\dt'     # tables exist

# API
curl -s localhost:8000/health   # -> 200
curl -s localhost:8000/ready    # -> 200
pm2 logs pas-api --lines 30      # "Storage/Health monitoring started"; no OpenTelemetry lines

# Dashboard: browse http://<pi-ip>:3000 and log in as super_admin

# LED path (FreeSWITCH Lua -> API -> UDP 8081 -> daemon)
curl -s 'localhost:8000/api/dashboard/led-trigger?msg=CALL:RINGING'
pm2 logs pas-led --lines 10      # shows the state change

# Telephony end-to-end: place a SIP call to the Pi:5060, walk the IVR
#   (PIN -> zone -> record), then confirm:
docker exec pas-postgres psql -U pas_admin -d pas_engine -c \
  'SELECT id, created_at FROM announcement_logs ORDER BY id DESC LIMIT 3;'
ls -lt pas-backend/recordings | head      # a new recording file

# Memory headroom under load (run a broadcast / TTS pre-gen while watching):
free -h ; vmstat 2 5                       # confirm no sustained swap thrash

# Settings endpoints (alerts / IVR number / NTP) — these REQUIRE an admin bearer token:
TOKEN=$(curl -s -X POST localhost:8000/api/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"super_admin","password":"super_secret_password"}' \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -s localhost:8000/api/settings/alerts -H "Authorization: Bearer $TOKEN" | python3 -m json.tool
curl -s localhost:8000/api/settings/ivr    -H "Authorization: Bearer $TOKEN"
curl -s localhost:8000/api/settings/ntp    -H "Authorization: Bearer $TOKEN"
```

Idle RAM with the full app up should sit around **~1–1.5 GB**, leaving headroom on 4GB.

For step-by-step feature testing (including how to verify the IVR dial-in number change and the
SNMP alerts **without an amplifier attached**), see [TESTING.md](TESTING.md).

---

## 9. Operations

**Update / redeploy:**

```bash
git pull
# backend deps (only if requirements changed):
cd pas-backend && source venv/bin/activate && pip install -r requirements.txt && deactivate && cd ..
# dashboard rebuild + restage:
cd pas-dashboard && NODE_OPTIONS=--max-old-space-size=768 npm run build \
  && cp -r public .next/standalone/ && cp -r .next/static .next/standalone/.next/ && cd ..
# restart host processes + infra:
pm2 restart all
docker compose -f pas-backend/docker/docker-compose.yml up -d --build
```

**FreeSWITCH config changes:** edit files under `pas-backend/config/freeswitch/` (they're
bind-mounted into the container), then reload without a rebuild:

```bash
docker exec pas-freeswitch fs_cli -x 'reloadxml'
```

**Logs:** `pm2 logs [pas-api|pas-dashboard|pas-led]`,
`docker compose -f pas-backend/docker/docker-compose.yml logs -f <service>`.

**Health at a glance:** `pm2 status`, `docker compose ps`, `docker stats`, `free -h`.
