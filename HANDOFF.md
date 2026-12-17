# PAS Engine — Session Handoff / Project State

> Handoff notes so work can continue on another machine (or a fresh Claude
> session). Read this first. Last updated end of the cloud-VM session that got
> the IVR + SIP broadcast working end to end.

**Canonical product docs (prefer these for delivery):**

| Doc | Purpose |
|-----|---------|
| [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md) | Codebase map, stack, components, features |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Break/fix solutions runbook |
| [DEPLOYMENT.md](DEPLOYMENT.md) | Install on Pi |
| [TESTING.md](TESTING.md) | Feature test procedures |
| [deploy/factory/README.md](deploy/factory/README.md) | Golden image / production line |

## What this system is
Platform/Public Announcement System. An officer calls a SIP IVR, authenticates
(PIN), picks a zone, and either records an announcement or broadcasts live; audio
is played out a network **PA amplifier** (a SIP endpoint) for that zone.

## Topology (single Raspberry Pi 5, user `ads`, `~/pas-engine`)
- **Host (PM2):** `pas-api` (FastAPI/uvicorn :8000), `pas-dashboard` (Next.js
  standalone :3000), `pas-led`.
- **Docker (`pas-backend/docker/docker-compose.yml`):** `postgres` (:5432),
  `redis` (:6379), `freeswitch` (host networking), `ivr-listener`.
- **Repo** `Autometers-Alliance/pas-engine`, deployed by `git pull` (NEVER
  re-clone on the Pi — `.env` is gitignored and holds real secrets).
- Pi LAN IP was `192.168.102.108`; amplifier `192.168.102.154`.

## What works (verified)
- IVR: dial **9090** → welcome → **PIN** auth → **zone** auth → action menu.
- **TTS = local Piper** (`TTS_ENGINE=piper`, models in `pas-backend/models/piper`,
  `pip install piper-tts`) with eSpeak NG fallback. Azure was dropped (dead key).
  Prompt WAVs are gitignored; regenerate via `scripts/generate_ivr_prompts.py`.
- **Health endpoint** healthy (DB/Redis/FreeSWITCH) after fixing env-var name
  mismatches + adding `load_dotenv()` in `app/main.py`.
- **SIP amplifier integration** — see next section.
- **Live broadcast** (option 2): bridges caller → amp extension.
- **Recorded broadcast** (option 1): record → confirm (press 1) → originate to
  amp + playback the recording.

## The amplifier (critical, non-obvious)
- It's an **Autometers Toradex (Colibri iMX6) board** at `192.168.102.154`
  running **pjsua** (`/home/root/config.cfg`, launched by `/home/root/sip_run.sh`).
- It **registers to FreeSWITCH as a SIP extension** with `--auto-answer 200`.
  Configured for testing as ext **`1004`** / password `1234`, registrar
  `192.168.102.108:5060`.
- Audio integration is **SIP only** — the broadcaster bridges/originates to the
  amp's extension. The old GStreamer RTP-on-5004 path does NOT work (amp speaks
  SIP; port 5004 closed). The board also has a proprietary protocol on TCP 9999
  + a web config UI (port 80) but we don't use those.
- Zone→amp mapping is the **`zones.sip_extension`** column (migration 003),
  surfaced as "Amplifier SIP Extension" in the dashboard Zones add/edit modals.
  `zone_auth.lua` returns it from `/api/zones/verify` and stashes it in the
  `pas_amp_ext` channel var; `pas_live_broadcast.lua` / `pas_confirm.lua` use it.

## FreeSWITCH image gotchas (important)
- Running image is **`bytedesk/freeswitch:latest`** (ARM64). Its `conf_dir` is
  **`/usr/local/freeswitch/etc/freeswitch`** and share tree
  `/usr/local/freeswitch/share/freeswitch` — NOT `/etc/freeswitch` / `/usr/share`.
  Mounts must target those or custom config is silently ignored.
- The image **entrypoint runs `sed -i` on config files at boot**, so you CANNOT
  bind-mount `vars.xml` / `dialplan/default.xml` / `sip_profiles/internal.xml`
  (the `sed` fails "device busy" and the container crash-loops). These three are
  instead **baked into a derived image** via `docker/Dockerfile.freeswitch`
  (COPY) from pre-patched copies in `config/freeswitch/fs-image/`. Compose
  `build`s this image. Patches baked in:
  - `vars.xml`: `external_rtp_ip`/`external_sip_ip` → `$${local_ip_v4}` (no STUN/WAN IP → LAN audio works)
  - `default.xml`: removed the `sleep(10000)` default-password warning (10s dead air)
  - `internal.xml`: `enable-timer=false` (SIP session timers OFF)
- **Session timers were the cause of the ~10s live-call drop** (a `Session-Expires`
  re-INVITE → `BYE cause=408 "ACK Timeout"`). Disabling them (now baked in) fixed
  live broadcast. The IVR call is also locked to **G.711** (`absolute_codec_string`
  in `pas_entry`) so bridging needs no codec re-INVITE.

## Open issue at handoff
- After a **cold power-off of the Pi + amp**, the amp's pjsua **registered but
  stopped auto-answering** — a direct call to `1004` rang with no `200 OK`, so
  broadcasts were silent. Fix is board-side: restart pjsua cleanly (it answered
  fine when started in order). Likely the cold boot left pjsua up without its
  audio device / before it was ready. TODO: make the board's autostart bring
  pjsua up reliably after a power cut (e.g. after audio is ready; maybe sequence
  vs the `zoneAmp` process), and/or shorten pjsua `--reg-timeout` so it
  re-registers fast after a FreeSWITCH restart.

## Other TODO / nice-to-have
- True open-mic live works via bridge now (session timers fixed); a hardware
  paging console as the SIP source is ideal long-term.
- Silence the dead MinIO storage-monitor log spam (`Failed to resolve 'minio'`)
  — removed service, monitoring code still tries it.

## Useful commands
```bash
# On the Pi
pm2 status; pm2 logs pas-api --lines 50 --nostream
curl -s localhost:8000/health | python3 -m json.tool
# Boot reliability (Phase 2) — after power cut, stack should self-start via pas-boot:
systemctl status pas-boot --no-pager; cat /var/lib/pas/boot-status; journalctl -u pas-boot -b --no-pager | tail -40
sudo systemctl start pas-boot   # manual recovery re-run
sudo docker compose -f pas-backend/docker/docker-compose.yml up -d --build freeswitch
sudo docker exec pas-freeswitch fs_cli -x "sofia status profile internal reg" | grep -A4 sip:1004
# Dashboard rebuild (Next.js standalone needs static staging):
cd pas-dashboard && NODE_OPTIONS=--max-old-space-size=768 npm run build \
  && cp -r public .next/standalone/ && cp -r .next/static .next/standalone/.next/ \
  && pm2 restart pas-dashboard
# Apply a migration to the live DB:
sudo docker exec -i pas-postgres psql -U pas_admin -d pas_engine < pas-backend/migrations/00X_*.sql
```

## Key paths
- IVR dialplan: `pas-backend/config/freeswitch/pas_ivr.xml` (entry `9090`)
- IVR Lua: `pas-backend/config/freeswitch/scripts/` (pin_auth, zone_auth,
  pas_action_handler, pas_confirm, pas_live_broadcast, trigger_led)
- Backend API: `pas-backend/app/` (main.py, ivr_routes.py, tts_*.py, monitoring/)
- Dashboard: `pas-dashboard/` (Next.js; API base auto-detects browser host in `lib/api.ts`)
