# PAS Engine — Factory image & production line

This folder is **Phase 3**: how you turn a working Pi into a **versioned flashable image**, ship many units, and later **update software** without confusion.

---

## Mental model

```text
┌────────────────────────────────────────────────────────────┐
│  ENGINEERING / RELEASE                                     │
│  - develop & test on lab Pi                                │
│  - bump deploy/factory/VERSION                             │
│  - prepare-golden.sh on a clean golden Pi                  │
│  - capture-image.sh → pas-engine-pi5-vX.Y.Z.img.xz         │
│  - store artifact in release storage                       │
└──────────────────────────┬─────────────────────────────────┘
                           │
                           ▼
┌────────────────────────────────────────────────────────────┐
│  PRODUCTION LINE (one flash per unit)                      │
│  - Raspberry Pi Imager → Use custom → that .img.xz         │
│  - (optional) set Wi‑Fi / SSH in Imager                    │
│  - power-on smoke: pas-boot → /health                      │
│  - box & ship                                              │
└──────────────────────────┬─────────────────────────────────┘
                           │
                           ▼
┌────────────────────────────────────────────────────────────┐
│  CUSTOMER SITE                                             │
│  - power on → services auto-start (Phase 2)                │
│  - login → setup wizard (Phase 1)                          │
│  - configure amp SIP registrar to this Pi                  │
└────────────────────────────────────────────────────────────┘
```

**One software flash point per unit at manufacturing.** Site-specific data is wizard/config, not a second install.

---

## Build a golden image (release)

On a **golden Pi** that already runs PAS (DEPLOYMENT.md + install-pas-boot.sh done once):

```bash
cd /home/ads/pas-engine
# Ensure latest code is present (rsync/git as you prefer)

# Edit version for this release
echo "1.3.0" > deploy/factory/VERSION

# Seal for factory (opens setup wizard on customer first login)
# SSH is left ENABLED (identity key-regen is OFF by default — safer for headless).
sudo bash deploy/factory/prepare-golden.sh

sudo poweroff
```

On the **imaging PC**, insert the card:

```bash
# macOS: diskutil list  → note /dev/rdiskN
# Linux: lsblk           → note /dev/sdX
sudo bash deploy/factory/capture-image.sh /dev/rdiskN ~/releases/pas-engine-pi5-v1.3.0.img
```

### Shrink before shipping (required for other 32GB cards)

A raw `dd` of the golden card is **the full card size** (e.g. 29.7 GiB). Other
vendors’ “32 GB” cards are often only **~29.0 GiB** → flash fails even though both
say 32 GB. Empty free space is still stored in the image.

**Always shrink** so the `.img` is only OS + partitions in use (~12–20 GiB typical),
then compress. First boot expands the rootfs to fill the target card.

```bash
# On Linux (Ubuntu VM is fine). Needs free disk ≈ size of .img while working.
# If you only have .img.xz, the script decompresses first.

sudo bash deploy/factory/shrink-image.sh ~/releases/pas-engine-pi5-v1.3.0.img
# or
sudo bash deploy/factory/shrink-image.sh ~/releases/pas-engine-pi5-v1.3.0.img.xz

# Ship / flash the shrunk artifact:
#   ~/releases/pas-engine-pi5-v1.3.0-shrunk.img.xz
xz -T0 -9 ~/releases/pas-engine-pi5-v1.3.0.img   # only if you skipped shrink-image's xz
```

| File | What it is |
|------|------------|
| `…-v1.3.0.img` | Full card clone — **do not** distribute for mass flash |
| `…-v1.3.0.img.xz` | Compressed full card — still expands to **full** size when flashing |
| `…-v1.3.0-shrunk.img.xz` | **Use this** — fits smaller 32 GB cards |

macOS cannot run PiShrink natively (no ext4 resize). Copy the image to Linux, shrink, copy back.

### Shrinking on a Mac via Multipass — the three traps

All three of these have bitten a release. In order:

**1. Shrink IN PLACE if the disk is tight.** Giving PiShrink a second filename makes it
**copy the whole 30 GB image first**. Rename the file to its final `-shrunk` name up front and
pass one argument:

```bash
mv ~/releases/pas-engine-pi5-vX.Y.Z.img ~/releases/pas-engine-pi5-vX.Y.Z-shrunk.img
multipass mount ~/releases pas-shrink:/mnt/mac-releases
multipass exec pas-shrink -- sudo bash -c \
  'cd /mnt/mac-releases && pishrink.sh -Z pas-engine-pi5-vX.Y.Z-shrunk.img'
```

Peak disk then never exceeds the raw capture (~32 GB), and PiShrink hands ~12 GB back as soon
as it truncates.

**2. The captured image must be owned by you, not root.** `capture-image.sh` runs under sudo;
Multipass maps the *host user* into the guest, so a root-owned file appears as `nobody` and
PiShrink dies with `Permission denied`. The script now chowns it back automatically — if you
capture some other way, do it yourself.

**3. `pishrink.sh: ERROR occurred ... xz failed with rc 0` is a LIE. Read it: rc 0 is success.**
The Multipass sshfs mount cannot do `chmod` at all (`EOVERFLOW`), so xz writes the archive fine
and then fails on the final permission change. PiShrink turns that into a fatal error. The
archive is complete and valid — but it lands owned by the guest's uid (1000) with mode `0600`,
which on the Mac is a user that does not exist, so you cannot even read it. Fix it, then verify:

```bash
sudo chown $(id -un):staff ~/releases/pas-engine-pi5-vX.Y.Z-shrunk.img.xz
sudo chmod 644 ~/releases/pas-engine-pi5-vX.Y.Z-shrunk.img.xz
xz -t ~/releases/pas-engine-pi5-vX.Y.Z-shrunk.img.xz   # MUST pass before you ship it
```

**Never ship an archive you have not `xz -t`'d.** It is the only thing standing between a
PiShrink misfire and a production line flashing corrupt cards.

### Flash with SSH always on (recommended on Mac)

Erases the card, writes the golden `.img.xz`, forces boot `ssh` flag, and disables the
broken identity firstboot that previously closed port 22:

```bash
# Pi OFF, SD in Mac — type ERASE when asked
bash deploy/factory/flash-golden-with-ssh.sh \
  ~/releases/pas-engine-pi5-v1.3.0-shrunk.img.xz \
  /dev/disk4
```

Or use **Raspberry Pi Imager → Use custom →** the **`-shrunk.img.xz`**, and in **OS customisation**
enable **SSH** (password auth). Still run `flash-golden-with-ssh.sh` patch step if you
use an older golden that had identity firstboot enabled.

> **Lab note:** Host keys are shared across units when identity regen is off. Fine for
> lab/QA; for production unique keys use `PAS_REGEN_IDENTITY=1` on prepare (fixed script)
> or generate keys on first boot without disabling sshd.

Lab-only seal (do **not** reset setup wizard):

```bash
sudo bash deploy/factory/prepare-golden.sh --lab
```

---

## What prepare-golden does

| Step | Action |
|---|---|
| Version | Writes `/etc/pas-release` + `/etc/pas-version` |
| Boot | Re-runs `install-pas-boot.sh`, NTP helper, **IP helper + sudoers + arping** |
| Docker | `compose up -d` so images are on disk |
| PM2 | Starts **every** app in `ecosystem.config.js`, saves the dump, and **verifies none are missing** |
| Dashboard | Fails if standalone build missing |
| Wizard | `setup_complete=false` (unless `--lab`) |
| **Secret** | **Deletes `ip_config_secret` — units ship with the IP listener locked** |
| **Network** | **Deletes `pas-net`/`pas-pending` static profiles and Wi-Fi profiles; restores DHCP** |
| Identity | Enables one-shot regen of SSH host keys + machine-id on first boot of each clone |
| Cleanup | Logs / history |

Cloned units must not share SSH host keys — that is why `pas-firstboot-identity` exists.

### Why the seal refuses to run (v1.3.0+)

Factory mode now **aborts** rather than producing an image that is quietly wrong. Each of these
is invisible until a unit is already at a customer site:

| Check | Why it aborts |
|---|---|
| `ip_config_secret` is set | Every unit off the line would ship the **same** secret. One leaked device and anyone on any station's switch can re-address every PAS unit you have ever shipped. |
| A `pas-net` / `pas-pending` profile exists | Every clone boots on the **same hard-coded static IP** — guaranteed conflicts, no DHCP fallback. Units ship on DHCP; the site sets a static address afterwards. |
| A Wi-Fi profile exists | NetworkManager stores the SSID **and PSK in plaintext**, and it would be cloned onto every customer device. Override with `PAS_KEEP_WIFI=1` only if you truly mean it. |
| IP helper / sudoers missing | The IP-change feature would fail on every unit, silently. |

The PM2 step is also stricter than it looks. It used to run `pm2 start ecosystem.config.js` **only
if `pas-api` was absent** — so an app *added* to the ecosystem later (as `pas-ipcfg` was) never
started, and `pm2 save` wrote a boot list without it. The unit worked on the bench and lost the
service at the first power cycle. It now starts the whole ecosystem unconditionally and fails the
seal if any app is missing from the dump.

---

## Production line: code updates

There are **three different “update” paths**. Use the right one.

### A) New units on the line (manufacturing)

| When | What |
|---|---|
| Software release v1.2 ships | Engineering produces **new image** `pas-engine-pi5-v1.3.0.img.xz` |
| Production line | **Only flash the new image** on blank/new cards |
| Old v1.1 cards in stock | Either reflash to v1.2 **or** ship as v1.1 and track SKU by version |

**Do not** hand-run `git pull` on each unit on the line. That is not scalable or auditable.

Version on a unit:

```bash
cat /etc/pas-release
```

### B) Field / already-shipped units (keep site data)

When a customer already configured zones/PINs/NTP:

```bash
# 1. Deliver new tree to the Pi (rsync, USB stick, or signed tarball)
rsync -avz --exclude node_modules --exclude .git \
  ./pas-engine/ ads@<pi-ip>:~/pas-engine/

# 2. On the Pi:
sudo bash ~/pas-engine/deploy/factory/update-appliance.sh
```

This:

- rebuilds dashboard + refreshes Docker as needed  
- restarts PM2  
- **keeps Postgres volume** (setup, zones, alerts, etc.)  
- bumps `/etc/pas-release`

Optional flags:

```bash
SKIP_DASHBOARD_BUILD=1 SKIP_DOCKER_BUILD=1 sudo -E bash deploy/factory/update-appliance.sh
# (only if you already built elsewhere and only need restart/helpers)
```

### C) Full reflash (major break / recovery)

Flash a new image over the card. **Postgres is wiped** unless you backed up:

```bash
docker exec pas-postgres pg_dump -U pas_admin pas_engine > backup.sql
```

Restore after wizard or skip wizard if you restore `setup_complete=true`.

---

## Recommended release train

1. **Lab** — develop, Phase 1 wizard + Phase 2 boot tested.  
2. **Tag version** — bump `deploy/factory/VERSION` (semver).  
3. **Golden** — `prepare-golden.sh` on clean golden hardware.  
4. **Capture** — `capture-image.sh` + `xz` → artifact store.  
5. **QA flash** — one card from artifact, power-on, wizard, SIP smoke.  
6. **Line** — mass-flash same artifact only.  
7. **Field** — `update-appliance.sh` for units already at sites (when required).

---

## What is intentionally NOT automatic OTA

Out of the box there is **no** cloud auto-update. That avoids:

- surprise changes on station networks  
- partial updates bricking FreeSWITCH mid-release  
- unauthenticated code fetch  

If you need OTA later: signed tarball + `update-appliance.sh` over VPN, or a private apt/docker registry — design that as a separate project.

---

## Quick smoke after flash (QA)

```bash
# SSH in (password from Imager / factory default)
cat /etc/pas-release
systemctl is-active pas-boot
curl -s localhost:8000/health | python3 -m json.tool
# Browser :3000 → login → setup wizard should appear (setup_complete=false)
```

---

## Troubleshooting

| Symptom | Check |
|---|---|
| Nothing after boot | `journalctl -u pas-boot -b` ; `cat /var/lib/pas/boot-status` |
| Docker images missing | Golden prepare didn’t run compose; re-golden |
| Wizard doesn’t show | DB had `setup_complete=true`; re-run prepare without `--lab` |
| All units same SSH key | firstboot-identity didn’t run; check flag + unit |
| **SSH port 22 closed** after flash | Clone identity script left sshd broken — see below |
| Update broke SIP | `docker compose logs freeswitch` ; confirm dialplan bind-mount |

### Recover SSH (port 22 closed, PAS still up)

PAS can run while `sshd` is down. Fix needs **local console** (keyboard + HDMI) or the SD card on another machine:

**A) On the Pi (keyboard + monitor), log in as `ads`:**

```bash
sudo bash /home/ads/pas-engine/deploy/factory/fix-ssh.sh
# or one-liners:
sudo ssh-keygen -A
sudo systemctl enable --now ssh
ss -lntp | grep :22
```

**B) Boot partition only (Mac/PC card reader) — enables SSH on next boot if the service package is OK:**

```bash
# After inserting SD, bootfs is usually /Volumes/bootfs
touch /Volumes/bootfs/ssh
diskutil eject /Volumes/bootfs
```

If host keys were deleted and never recreated, **A** is required (B alone is not enough).

**C) After SSH is back, from the Mac:**

```bash
ssh-keygen -R 192.168.29.119   # drop old host key
ssh ads@192.168.29.119
```

