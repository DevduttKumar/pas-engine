<p align="center">
  <img src="pas-dashboard/public/pas-logo.svg" width="72" height="72" alt="PAS Engine Logo" />
</p>

<h1 align="center">PAS Engine — Telephone Interface Module</h1>

<p align="center">
  A Public Announcement System (PAS) appliance combining a SIP/IVR telephony engine, offline neural Text-to-Speech, zone amplifier broadcasting, and a web administration dashboard.
</p>

---

## Overview

PAS Engine lets authorized officers dial an IVR extension from a SIP softphone or desk phone, authenticate with a 4-digit PIN, pick a target zone, and either **record an announcement** or **broadcast live** to network PA amplifiers. Administrators manage PINs, zones, IVR voice prompts, logs, system health, and network settings from the Next.js dashboard.

### Core Call Flows

- **Recorded announcement:** Dial IVR (`9090` default) → Welcome & 4-digit PIN → Zone selection → `1` to record → Speak after beep & press `#` → Preview playback → `1` to confirm & broadcast (or `2` to re-record) → Audio plays out to the mapped zone amplifier.
- **Live broadcast:** Dial IVR → PIN & Zone → `2` for live broadcast → Real-time audio bridged to the zone amplifier → `#` to finish.
- **Web administration:** Open `http://<host>:3000` → First-boot setup wizard or dashboard for managing **Announcements**, **Users (PINs)**, **Zones**, **TTS Studio**, **System Health**, and **Settings** (SNMP alerts, IVR dial-in number, NTP, network).

---

## Architecture

```text
  SIP Phone ──SIP (:5060)──► FreeSWITCH (Docker, host networking)
                                 │  XML dialplan (pas_ivr.xml) + Lua IVR
                                 ▼
  Browser (:3000) ─────────► Next.js Dashboard ──► FastAPI Backend (:8000)
                                                        │
                              ┌─────────────────────────┼──────────────────────┐
                              ▼                         ▼                      ▼
                        PostgreSQL 16                Redis 7            Piper TTS / eSpeak
                       (Docker :5432)            (Docker :6379)         (Local ONNX WAVs)
```

| Component | Technology | Port / Interface | Role |
|---|---|---|---|
| **Dashboard (`pas-dashboard`)** | Next.js 16, React 19, TypeScript, Tailwind CSS v4 | `:3000` | Operator UI, setup wizard, Recharts metrics |
| **API (`pas-backend`)** | Python 3, FastAPI, Uvicorn | `:8000` | REST API, JWT auth, TTS, IVR hooks, health, Prometheus `/metrics` |
| **Database (`pas-postgres`)** | PostgreSQL 16 | `:5432` | Admins, PINs, zones, announcement logs, IVR scripts, settings |
| **Cache (`pas-redis`)** | Redis 7 | `:6379` | Volatile cache & short-lived locks |
| **PBX / IVR (`pas-freeswitch`)** | FreeSWITCH + XML + Lua | `:5060` SIP, `:8021` ESL | SIP call handling, IVR prompts, bridging & playback |
| **ESL Listener (`pas-ivr-listener`)** | Python (`esl_listener.py`) | ESL `:8021` | Persists call outcomes into `announcement_logs` |
| **LED Daemon (`pas-led`)** | Python (`gpiozero` / `lgpio`) | UDP `127.0.0.1:8081` | Raspberry Pi 5 GPIO status LEDs |
| **IP Config (`pas-ipcfg`)** | Python (`ip_config_listener.py`) | UDP `:8082` | Staged, revertible device IP configuration |

For the full stack breakdown, see [PAS_Engine_Tech_Stack.pdf](PAS_Engine_Tech_Stack.pdf) and [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md).

---

## Repository Structure

```text
pas-engine/
├── pas-backend/                 # FastAPI backend, TTS pipeline, FreeSWITCH config, Docker, services
│   ├── app/                     # FastAPI routes, auth, TTS engines, monitoring & SNMP alerts
│   ├── config/freeswitch/       # pas_ivr.xml dialplan, Lua IVR scripts, custom WAV prompts
│   ├── docker/                  # docker-compose.yml & Dockerfiles
│   ├── migrations/              # schema.sql (fresh install) + incremental 00X_*.sql migrations
│   ├── scripts/                 # Admin seeder, Piper voice downloader, IVR prompt generator
│   └── services/                # ESL listener, RTP broadcaster, LED controller, IP-config daemon
├── pas-dashboard/               # Next.js 16 operator web dashboard
├── deploy/                      # Raspberry Pi 5 systemd units, boot/network scripts, golden image tools
├── scripts/                     # Diagnostics, mock receiver, and probe utilities
├── ecosystem.config.js          # PM2 process configuration (API, dashboard, LED, IP-config)
└── db_schema.sql                # Legacy schema reference
```

---

## Getting Started

### 1. Full Appliance Deployment (Raspberry Pi 5 / Linux)

See [DEPLOYMENT.md](DEPLOYMENT.md) for full OS setup. Summary:

1. **Configure environment:**
   ```bash
   cp pas-backend/.env.example pas-backend/.env
   ```
2. **Start Docker infrastructure (PostgreSQL, Redis, FreeSWITCH, ESL listener):**
   ```bash
   docker compose -f pas-backend/docker/docker-compose.yml up -d --build
   ```
3. **Install backend dependencies & download Piper TTS voice models:**
   ```bash
   cd pas-backend
   python3 -m venv venv && source venv/bin/activate
   pip install -r requirements.txt
   bash scripts/download_piper_voices.sh
   python3 scripts/generate_ivr_prompts.py
   python3 scripts/create_admin.py
   ```
4. **Build the dashboard (standalone) & start host processes with PM2:**
   ```bash
   cd ../pas-dashboard
   npm ci && npm run build
   cp -r public .next/standalone/ && cp -r .next/static .next/standalone/.next/
   cd ..
   pm2 start ecosystem.config.js && pm2 save
   ```

### 2. Local Development (API + Dashboard Only)

1. **PostgreSQL:** Create user `pas_admin` (password `super_secret_password`) and database `pas_engine`, load `pas-backend/migrations/schema.sql`, and run `pas-backend/scripts/create_admin.py`.
2. **Backend (`:8000`):**
   ```bash
   cd pas-backend
   cp .env.example .env   # adjust DB_PORT, PIPER_MODEL_DIR, RECORDINGS_DIR if needed
   python -m venv .venv
   # activate .venv, then:
   pip install -r requirements.txt
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
3. **Dashboard (`:3000`):**
   ```bash
   cd pas-dashboard
   npm install
   npm run dev
   ```

### Default Admin Login

Running `pas-backend/scripts/create_admin.py` seeds the default administrator account:

- **Username:** `super_admin`
- **Password:** `super_secret_password`

*(Change this password after first login.)*

---

## Documentation

| Document | Description |
|---|---|
| [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md) | End-to-end call flows, architecture, and codebase map |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Raspberry Pi 5 installation and service wiring |
| [TESTING.md](TESTING.md) | Verification steps for API, SNMP alerts, IVR, and dashboard |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Production diagnostics and break/fix runbook |
| [TTS_INTEGRATION.md](TTS_INTEGRATION.md) | Piper, eSpeak NG, and optional Azure Speech setup |
| [SNMP_ALERT_TEST_PLAN.md](SNMP_ALERT_TEST_PLAN.md) | SNMP trap alerting verification |
| [PAS_Engine_Tech_Stack.pdf](PAS_Engine_Tech_Stack.pdf) | Printable one-page technology stack summary |
