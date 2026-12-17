# PAS Engine — Project Overview

**Public Announcement System (PAS)** appliance for station / campus use. An officer calls a SIP IVR from a softphone or desk phone, authenticates with a PIN, selects a **zone**, then either **records** an announcement or **live-broadcasts**. Audio is played out through a network **PA amplifier** (SIP endpoint) mapped to that zone.

| Item | Detail |
|------|--------|
| **Product form** | Single-board **Raspberry Pi 5** appliance (one flash / golden image) |
| **Repo** | `Autometers-Alliance/pas-engine` |
| **Typical path on Pi** | `/home/ads/pas-engine` |
| **Golden image** | `pas-engine-pi5-vX.Y.Z-shrunk.img.xz` (see `deploy/factory/`) |
| **Current factory line** | **v1.3.0** (adds remote IP change via Hercules, real FreeSWITCH logs, MinIO removed) |

Related docs: [DEPLOYMENT.md](DEPLOYMENT.md) · [TESTING.md](TESTING.md) · [TROUBLESHOOTING.md](TROUBLESHOOTING.md) · [deploy/factory/README.md](deploy/factory/README.md) · [HANDOFF.md](HANDOFF.md)

---

## 1. What the system does (end-user flows)

### 1.1 Recorded announcement

```text
Softphone → dial IVR (default 9090)
  → Welcome + 4-digit PIN
  → Zone digit
  → Press 1 = Record
  → Speak after beep → #
  → Playback of recording
  → Press 1 = confirm & broadcast  |  Press 2 = re-record
  → Thank-you (goodbye) → call hangs up
  → FreeSWITCH originates to zone amp SIP extension & plays the WAV
```

### 1.2 Live broadcast

```text
… same PIN + zone …
  → Press 2 = Live
  → Bridge caller media to zone amp
  → Press # → thank-you → hangup
```

### 1.3 Admin / operator (web)

- Browser → `http://<pi-ip>:3000`
- Login (JWT) → **Setup wizard** (first boot) or full dashboard
- Manage **zones**, **users/PINs**, **announcement logs**, **TTS / IVR prompts**, **settings** (email alerts, IVR dial-in number, NTP, **device network**)
- **Settings → Network** is where the site sets the shared secret for the IP-change listener, sees the current address, and confirms or reverts a pending change. The address itself is **only ever changed from Hercules** — see §6.1.

---

## 2. High-level architecture

```text
                    ┌─────────────────────────────────────────┐
                    │           Raspberry Pi 5 (host)          │
                    │                                         │
  Softphone ──SIP──►│  FreeSWITCH (Docker, host net :5060)    │
                    │       │ dialplan + Lua IVR              │
                    │       ▼                                 │
                    │  pas-api (PM2, :8000)  ◄── JWT dashboard │
                    │       │                                 │
                    │  PostgreSQL · Redis (Docker)            │
                    │  Piper TTS (host venv) → IVR WAVs       │
                    │  pas-led GPIO (PM2, UDP 8081)           │
                    │  pas-ipcfg (PM2, UDP 8082) ◄─┐          │
                    │  pas-boot (systemd) after power-on      │
                    └───────────────┬──────────────┼──────────┘
                                    │              │ SETIP / CONFIRM
                                    │              │ (plain UDP text)
                                    │        Hercules on the
                                    │        technician's laptop
                                    │        (same LAN)
                                    │ SIP to amp ext (e.g. 1004)
                                    ▼
                           PA amplifier (SIP endpoint)
```

**Design choice:** SIP is the only amp path that works in production. Older GStreamer RTP-to-port-5004 ideas do **not** drive the Autometers amp.

---

## 3. Runtime components

### 3.1 Host processes (PM2 + systemd)

| Name | Technology | Port / iface | Role |
|------|------------|--------------|------|
| **pas-api** | Python 3, FastAPI, Uvicorn | `:8000` | REST API, TTS, auth, IVR helpers, settings, health |
| **pas-dashboard** | Next.js 16 (standalone), React 19, Tailwind | `:3000` | Operator UI + setup wizard |
| **pas-led** | Python + gpiozero / lgpio | UDP `127.0.0.1:8081` | 4× GPIO status LEDs |
| **pas-ipcfg** | Python (stdlib) | UDP `0.0.0.0:8082` | Device IP change listener (Hercules). Owns the pending state + revert timer. Ships **locked** until a secret is set |
| **pas-boot** | systemd + bash | — | After power-on: Docker compose up + PM2 revive |

Defined in `ecosystem.config.js` and `deploy/pas-boot.service`. **`pm2 save` is mandatory** after adding a process — without it PM2's boot list is short and the service silently disappears at the first power cycle.

### 3.2 Docker services (`pas-backend/docker/docker-compose.yml`)

| Container | Image / build | Role |
|-----------|---------------|------|
| **pas-postgres** | `postgres:16-alpine` | Zones, PINs, admins, IVR scripts, settings, logs |
| **pas-redis** | `redis:7-alpine` | Cache / short-lived state |
| **pas-freeswitch** | Custom build on `bytedesk/freeswitch` (ARM64) | SIP PBX + IVR |
| **pas-ivr-listener** | App Dockerfile | ESL listener → DB call logging |

FreeSWITCH uses **host networking** so SIP/RTP and ESL (`:8021`) bind on the Pi LAN IP.

### 3.3 External / field devices

| Device | Protocol | Notes |
|--------|----------|-------|
| Softphone / desk phone | SIP register to FreeSWITCH | Lab: ext **1001** / password from `default_password` (often `1234`) |
| PA amplifier | SIP register + auto-answer | Lab: ext **1004**; mapped per zone as `zones.sip_extension` |
| Operator PC | HTTPS/HTTP to dashboard | Same LAN as Pi |
| Optional LEDs | GPIO BCM 17, 27, 22, 23 | Heartbeat / readiness / call / broadcast |

---

## 4. Repository layout (codebase map)

```text
pas-engine/
├── pas-backend/                 # API, TTS, FreeSWITCH config, Docker, services
│   ├── app/                     # FastAPI application
│   │   ├── main.py              # App entry, core routes
│   │   ├── auth.py              # Admin JWT login / password
│   │   ├── ivr_routes.py        # Zone verify, recording-complete, broadcast hooks
│   │   ├── tts_*.py             # Piper / eSpeak / Azure (optional) pipeline
│   │   ├── settings_*.py        # Alerts, IVR dial-in, NTP, network
│   │   ├── setup_routes.py      # First-boot wizard API
│   │   ├── fs_event_logs.py     # ESL event stream -> dashboard FreeSWITCH logs
│   │   ├── dashboard_monitoring.py
│   │   └── monitoring/          # Health, email, SNMP stubs, metrics
│   ├── config/freeswitch/
│   │   ├── pas_ivr.xml          # Live IVR dialplan (bind-mounted)
│   │   ├── scripts/*.lua        # PIN/zone/action/confirm/live/LED
│   │   ├── sounds/custom/*.wav  # Generated prompts (not always in git)
│   │   └── fs-image/            # Files baked into FreeSWITCH image
│   ├── docker/                  # compose + Dockerfiles
│   ├── migrations/              # SQL schema increments
│   ├── services/                # led_controller, esl_listener, ip_config_listener, gstreamer_*
│   └── scripts/                 # download Piper voices, generate IVR WAVs
├── pas-dashboard/               # Next.js UI
│   ├── app/                     # Pages (login, home)
│   ├── components/              # Panels, SetupWizard, modals
│   └── lib/api.ts               # API client (host-relative :8000)
├── deploy/
│   ├── pas-boot.sh / install-pas-boot.sh
│   ├── pas-set-ntp.sh           # privileged: time source
│   ├── pas-set-ip.sh            # privileged: staged, revertible IP change
│   ├── pas-ipcfg.service        # systemd alternative to the PM2 app
│   └── factory/                 # Golden image prepare/capture/flash/update
├── scripts/
│   └── pas-ipcmd.py             # Hercules protocol from Mac/Linux
├── DEPLOYMENT.md
├── TESTING.md
├── TROUBLESHOOTING.md           # This pack’s solution guide
└── PROJECT_OVERVIEW.md          # This file
```

---

## 5. Technology stack (what was used)

### Backend & data

| Layer | Choice | Why |
|-------|--------|-----|
| API | **FastAPI** + Uvicorn | Fast REST, easy Pi deploy |
| Auth | **JWT** (PyJWT) + bcrypt passwords | Admin dashboard |
| DB | **PostgreSQL 16** | Zones, PINs, scripts, settings |
| Cache | **Redis 7** | Lightweight cache (no RabbitMQ) |
| Config | **python-dotenv** + `system_settings` table | `.env` + runtime settings UI |
| TTS primary | **Piper** (`piper-tts`) offline neural | No cloud dependency |
| TTS fallback | **eSpeak NG** | Always-available backup |
| Audio tooling | **ffmpeg** | Resample to 8 kHz mono for IVR |
| Metrics | **prometheus-client** | `/metrics` |
| Alerts | SMTP email (+ SNMP optional code) | Ops notifications |

### Telephony

| Layer | Choice | Why |
|-------|--------|-----|
| PBX | **FreeSWITCH 1.10** (bytedesk ARM64 image + custom Dockerfile) | SIP IVR + bridge/originate |
| IVR logic | **XML dialplan** + **Lua** scripts | PIN/zone menus, record, live |
| ESL | FreeSWITCH ESL + Python listener | Call completion logging |
| Codecs on IVR | **PCMA/PCMU (G.711)** locked | Avoid re-INVITE drops to softphone/amp |

### Frontend

| Layer | Choice |
|-------|--------|
| Framework | **Next.js 16** App Router, standalone output |
| UI | **React 19**, **Tailwind CSS 4** |
| Charts | **Recharts** (health/metrics panels) |

### Appliance / ops

| Layer | Choice |
|-------|--------|
| Process manager | **PM2** (API, dashboard, LED) |
| Boot | **systemd** `pas-boot.service` |
| Containers | **Docker Compose** |
| GPIO | **gpiozero** + **python3-lgpio** (Pi 5) |
| Factory | bash scripts under `deploy/factory/` |

---

## 6. Functional modules (by feature)

| Feature | Where it lives | Notes |
|---------|----------------|-------|
| **IVR dialplan** | `config/freeswitch/pas_ivr.xml` | Entry number in DB `ivr_dialin_number` (default **9090**) |
| **PIN auth** | `pin_auth.lua` → `/api/...` passkey verify | PINs in `passkeys` |
| **Zone auth** | `zone_auth.lua` → `/api/zones/verify` | Returns `sip_extension` for amp |
| **Record path** | `pas_do_record` → `pas_confirm.lua` → `pas_record_done` | Goodbye + hangup via **transfer** |
| **Live path** | `pas_live_broadcast.lua` → bridge | End on `#` → goodbye |
| **TTS / Studio** | `tts_service.py`, dashboard TTS panel | Regenerate prompts → `sounds/custom/` |
| **English voice** | Piper `en_US-lessac-medium` | Slower rate: `PIPER_LENGTH_SCALE_EN=1.25` |
| **Hindi voice** | Piper `hi_IN-priyamvada-medium` | Maps from Swara-style profile |
| **Setup wizard** | `SetupWizard.tsx` + `setup_routes.py` | `setup_complete` flag |
| **Settings** | Settings panel + `settings_routes.py` | Alerts, IVR number, NTP |
| **Announcements log** | DB + Announcements panel | Refresh without full reload |
| **LED indicators** | `led_controller.py` | CALL:\* and BCAST:\* over UDP |
| **Health** | `/health`, `/ready`, dashboard System Health | DB / Redis / FreeSWITCH checks |
| **System Health logs** | `dashboard_monitoring.py` + `fs_event_logs.py` | Sources: api · call · database · **freeswitch** |
| **Device IP change** | `ip_config_listener.py` + `deploy/pas-set-ip.sh` | Hercules over UDP 8082 — see §6.1 |
| **Factory image** | `prepare-golden` / `capture` / `flash-golden-with-ssh` | One-flash appliance |

---

## 6.1 Device IP address change (Hercules)  — v1.3.0

A deployed unit gets a static station address without anyone opening a terminal. The technician
sends one line of plain text from **Hercules** (the Windows UDP/TCP terminal) to the Pi on
**UDP 8082**; the Pi validates it, applies it through NetworkManager, and restarts the interface.

```text
Technician's laptop (same LAN)              Raspberry Pi
  Hercules ──UDP 8082──► pas-ipcfg ──sudo──► pas-set-ip.sh ──► NetworkManager (nmcli)
           ◄── ACCEPTED (from the OLD address — carries the countdown)
                          … interface bounces …
           ◄── APPLIED   (from the NEW address — best-effort)
```

**Wire format** (also spoken by `scripts/pas-ipcmd.py`, for Mac/Linux — Hercules is Windows-only):

```text
PING    <secret>
STATUS  <secret>
SETIP   <secret> 192.168.1.50 255.255.255.0 192.168.1.1 [window-seconds]
CONFIRM <secret>
REVERT  <secret>
```

### The change is never committed outright

`SETIP` applies the address and **arms a revert timer**. The operator must reconnect *on the new
address* and `CONFIRM` (or press **Keep This Address** in the dashboard) before it expires. Every
failure path lands back on the old address:

| What goes wrong | What happens |
|---|---|
| Operator never confirms | Timer expires → old address returns |
| Gateway unreachable | Self-check reverts early, no human needed |
| Address already in use | **ARP probe refuses it before applying** |
| `pas-ipcfg` crashes mid-window | Pending state is on disk → reverts on restart |
| Power cut mid-window | The old NM profile keeps `autoconnect=yes`, so the Pi simply boots back onto it |

The new address goes into a **separate** NetworkManager profile (`pas-pending` → renamed `pas-net`
on confirm), so the working profile is never mutated and reverting is just "activate the old one".

### Design constraints worth knowing

- **Same LAN only.** Hercules must be able to route to the Pi. Broadcast rescue
  (`255.255.255.255`, for when the address is unknown or wrong) **never crosses a router**. This is
  *not* internet reachability — a remote office needs a VPN into the station network.
- **The API cannot change the address.** `/api/settings/network` is read-only plus
  confirm/revert/secret. The dashboard sends the same UDP commands to the daemon over loopback, so
  there is exactly **one** owner of the pending state and the revert timer.
- **Ships fail-closed.** No secret in the golden image → the listener refuses every command. The
  secret cannot come from Hercules (you would need it to set it), so it is set in the dashboard.
- **Authentication is a shared secret over plaintext UDP.** Adequate on a contained station LAN;
  do **not** expose 8082 beyond it.
- On a Pi that is also on Wi-Fi, set `PAS_NET_IFACE: 'eth0'` — otherwise `wlan0` holds the default
  route and would be the interface re-addressed.

---

## 7. Data model (simplified)

| Table / area | Purpose |
|--------------|---------|
| `clients` | Tenant / site identity |
| `passkeys` | Officer PINs |
| `zones` | Zone number, name, **`sip_extension`** (amp) |
| `admins` | Dashboard users |
| `ivr_scripts` | Prompt text + audio URLs |
| `announcement_logs` | Completed / in-progress calls |
| `system_settings` | Key/value: setup_complete, ivr_dialin_number, NTP, SMTP, amp_ip, `ip_config_secret` (**never shipped in the golden image**), … |

Migrations live in `pas-backend/migrations/` (apply with `psql` into `pas_engine`).

---

## 8. Network ports (appliance)

| Port | Service |
|------|---------|
| **3000** | Dashboard |
| **8000** | API |
| **5060** | SIP (FreeSWITCH internal) |
| **5080** | SIP external profile (if used) |
| **8021** | FreeSWITCH ESL |
| **5432** | PostgreSQL (LAN-exposed by compose; lock down in production if needed) |
| **6379** | Redis |
| **22** | SSH (golden images keep SSH enabled for lab) |
| **8081/UDP** | LED daemon (localhost only) |
| **8082/UDP** | Device IP-change listener (`pas-ipcfg`) — LAN, secret-authenticated, refuses everything until a secret is set |

---

## 9. Default lab credentials (change in production)

| Item | Typical lab value |
|------|-------------------|
| Linux user | `ads` |
| Dashboard / API admin | `super_admin` / `super_secret_password` |
| Softphone | `1001` / `1234` (FreeSWITCH default_password) |
| Amp extension | `1004` / `1234` (example) |
| IVR number | **9090** (factory default; Settings can change, e.g. to 7070) |
| ESL password | `ClueCon` |
| IP-change secret | **none** — units ship locked; the site sets it in Settings → Network |

---

## 10. IVR call state & LEDs (quick reference)

| LED (BCM) | Job |
|-----------|-----|
| GPIO **17** | Heartbeat (alive) |
| GPIO **27** | Readiness (API down → blink) |
| GPIO **22** | Call state (ring / auth / zone / recording) |
| GPIO **23** | Broadcast active |

Call LED messages (examples): `CALL:RINGING`, `CALL:AUTH`, `CALL:ZONE:1`, `CALL:RECORDING`, `CALL:IDLE`.

---

## 11. Factory / release model

1. Engineer builds & tests on a golden Pi.  
2. Bump `deploy/factory/VERSION`.  
3. `sudo PAS_COMMIT=$(git rev-parse --short HEAD) bash deploy/factory/prepare-golden.sh` → poweroff.  
4. Capture the card → **shrink** (PiShrink, on Linux) → `xz`. **Verify with `xz -t` before shipping.**  
5. Production line flashes `pas-engine-pi5-vX.Y.Z-shrunk.img.xz` (the full-card `.img` still expands to the whole card and will not fit a smaller "32 GB" card).  
6. Customer first login → **setup wizard**.  
7. Field updates: `deploy/factory/update-appliance.sh` (keeps DB) **or** full reflash (wipes DB).

Since v1.3.0 the seal **refuses to build** an image that would carry the lab's officer PINs, zones,
call logs, recordings, Wi-Fi password or IP secret, or whose PM2 boot list is missing a service.
`/etc/pas-release` records `PAS_VERSION` **and `PAS_COMMIT`**, so a unit in the field traces to source.

There is **no cloud OTA** by default (intentional).

---

## 12. What this project is *not*

- Not a multi-site SaaS control plane (single appliance).  
- Not cloud-dependent for TTS/IVR (Piper is local).  
- Not driving the amp via raw RTP 5004 in the current product path.  
- SNMP UI is largely dormant; email alerts are the active path.
- The IP-change feature is **LAN re-addressing**, not internet reachability. It does not make the Pi reachable from outside the station network — that needs a VPN/tunnel and is a separate piece of infrastructure.
- No object storage. MinIO was never deployed and was removed in v1.3.0; recorded audio lives on the local disk.

---

*For break/fix procedures, use [TROUBLESHOOTING.md](TROUBLESHOOTING.md).*
