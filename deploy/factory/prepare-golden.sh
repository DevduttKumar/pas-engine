#!/usr/bin/env bash
#
# prepare-golden.sh — seal a working Pi as a factory "golden" appliance before
# imaging the SD/NVMe. Run ON the Pi as root (after DEPLOYMENT + pas-boot work):
#
#   cd /home/ads/pas-engine
#   sudo bash deploy/factory/prepare-golden.sh
#
# Modes:
#   (default)     full factory seal: setup_complete=false, clean logs, ready to image
#   --lab         keep setup_complete as-is; still write version + ensure boot unit
#   --dry-run     print actions only
#
# After this succeeds, shut down and capture the card (see README.md).
#
set -euo pipefail

PAS_ROOT="${PAS_ROOT:-/home/ads/pas-engine}"
PAS_USER="${PAS_USER:-ads}"
VERSION_FILE="${PAS_ROOT}/deploy/factory/VERSION"
COMPOSE_DIR="${PAS_ROOT}/pas-backend/docker"
DRY_RUN=0
LAB_MODE=0

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --lab) LAB_MODE=1 ;;
    -h|--help)
      sed -n '2,20p' "$0"
      exit 0
      ;;
  esac
done

run() {
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "DRY: $*"
  else
    eval "$@"
  fi
}

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root: sudo bash deploy/factory/prepare-golden.sh" >&2
  exit 1
fi

[[ -d "$PAS_ROOT" ]] || { echo "PAS_ROOT missing: $PAS_ROOT" >&2; exit 1; }
[[ -f "$VERSION_FILE" ]] || { echo "Missing $VERSION_FILE" >&2; exit 1; }

VERSION=$(tr -d '[:space:]' < "$VERSION_FILE")
[[ -n "$VERSION" ]] || { echo "VERSION file empty" >&2; exit 1; }

echo "=== PAS factory prepare-golden ==="
echo "  PAS_ROOT=$PAS_ROOT"
echo "  PAS_USER=$PAS_USER"
echo "  VERSION=$VERSION"
echo "  LAB_MODE=$LAB_MODE DRY_RUN=$DRY_RUN"
echo

# --- 1. Version stamp ---
# PAS_COMMIT lets a unit in the field be traced back to source. The Pi's copy of the repo
# is not a git checkout (code arrives by rsync), so the release engineer passes the SHA in:
#   sudo PAS_COMMIT=$(git rev-parse --short HEAD) bash deploy/factory/prepare-golden.sh
echo "[1/8] Writing /etc/pas-release"
COMMIT="${PAS_COMMIT:-unknown}"
if [[ "$COMMIT" == "unknown" && "$LAB_MODE" -eq 0 ]]; then
  echo "  WARN: PAS_COMMIT not set — this image will not be traceable to a git commit"
fi
run "install -d -m 755 /etc"
run "printf 'PAS_VERSION=%s\nPAS_COMMIT=%s\nPAS_BUILT_AT=%s\nPAS_ROOT=%s\n' \
  '$VERSION' '$COMMIT' '$(date -u +%Y-%m-%dT%H:%M:%SZ)' '$PAS_ROOT' > /etc/pas-release"
run "cp '$VERSION_FILE' /etc/pas-version"
run "chown root:root /etc/pas-release /etc/pas-version"

# --- 2. Ensure boot unit + privileged helpers (NTP, IP) ---
echo "[2/8] Ensuring pas-boot + NTP/IP helpers"
if [[ -f "${PAS_ROOT}/deploy/install-pas-boot.sh" ]]; then
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "DRY: bash ${PAS_ROOT}/deploy/install-pas-boot.sh"
  else
    PAS_ROOT="$PAS_ROOT" PAS_USER="$PAS_USER" bash "${PAS_ROOT}/deploy/install-pas-boot.sh"
  fi
else
  echo "WARN: install-pas-boot.sh missing — install Phase 2 first"
fi

if [[ -f "${PAS_ROOT}/deploy/pas-set-ntp.sh" ]]; then
  run "install -o root -g root -m 755 '${PAS_ROOT}/deploy/pas-set-ntp.sh' /usr/local/sbin/pas-set-ntp.sh"
  run "printf '%s\n' '${PAS_USER} ALL=(root) NOPASSWD: /usr/local/sbin/pas-set-ntp.sh' > /etc/sudoers.d/pas-ntp"
  run "chmod 440 /etc/sudoers.d/pas-ntp"
  run "visudo -c -f /etc/sudoers.d/pas-ntp"
fi

# IP-address change (Settings → Network, and the Hercules UDP listener on 8082).
# Same shape as the NTP helper: root-owned, non-writable by PAS_USER, one sudoers grant.
if [[ -f "${PAS_ROOT}/deploy/pas-set-ip.sh" ]]; then
  run "install -o root -g root -m 755 '${PAS_ROOT}/deploy/pas-set-ip.sh' /usr/local/sbin/pas-set-ip.sh"
  run "printf '%s\n' '${PAS_USER} ALL=(root) NOPASSWD: /usr/local/sbin/pas-set-ip.sh' > /etc/sudoers.d/pas-ip"
  run "chmod 440 /etc/sudoers.d/pas-ip"
  run "visudo -c -f /etc/sudoers.d/pas-ip"
  run "install -d -o '${PAS_USER}' -g '${PAS_USER}' -m 755 /var/lib/pas"

  # Duplicate-address detection needs arping. Without it the helper still works but
  # skips the collision check — bake it in now, since the customer site may be offline.
  if [[ "$DRY_RUN" -eq 0 ]]; then
    if ! command -v arping >/dev/null 2>&1; then
      apt-get install -y iputils-arping >/dev/null 2>&1 \
        && echo "  installed iputils-arping" \
        || echo "  WARN: could not install iputils-arping — duplicate-address detection will be SKIPPED on shipped units"
    else
      echo "  arping present"
    fi
  fi
else
  echo "WARN: deploy/pas-set-ip.sh missing — shipped units will NOT support IP change"
fi

# GPIO for the status LEDs. These are APT packages, deliberately not in requirements.txt
# (they will not install on a dev Mac), and a venv cannot see them — which is exactly how
# the first client unit shipped with all four LEDs dead and nothing saying so.
echo "[2b/8] Ensuring GPIO for the status LEDs"
if [[ "$DRY_RUN" -eq 0 ]]; then
  if ! python3 -c "import gpiozero, lgpio" >/dev/null 2>&1; then
    apt-get install -y python3-gpiozero python3-lgpio >/dev/null 2>&1 || true
  fi
  if python3 -c "import gpiozero, lgpio" >/dev/null 2>&1; then
    echo "  gpiozero + lgpio available to the SYSTEM python3"
  else
    echo "  WARN: gpiozero/lgpio still unavailable — the LED daemon will run in MOCK mode"
  fi
  # The daemon must run under the system python, not the venv, or it cannot see them.
  usermod -aG gpio "$PAS_USER" 2>/dev/null || true
fi

# --- 3. Docker images present (no pull if offline — fail clearly) ---
echo "[3/8] Ensuring Docker compose stack images exist"
if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "DRY: docker compose -f $COMPOSE_DIR/docker-compose.yml images / up -d"
else
  if ! sudo -u "$PAS_USER" docker info >/dev/null 2>&1 && ! docker info >/dev/null 2>&1; then
    echo "ERROR: Docker not running" >&2
    exit 1
  fi
  # Prefer root docker for reliability during factory seal
  docker compose -f "${COMPOSE_DIR}/docker-compose.yml" up -d --remove-orphans
  # List images so capture includes them in the rootfs (already on disk)
  docker compose -f "${COMPOSE_DIR}/docker-compose.yml" images
  docker images --format '{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}' | head -30
fi

# --- 4. PM2 dump ---
echo "[4/8] Ensuring PM2 process dump"
if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "DRY: sudo -u $PAS_USER pm2 start ecosystem.config.js && pm2 save"
else
  if sudo -u "$PAS_USER" -H bash -lc 'command -v pm2 >/dev/null'; then
    # ALWAYS `pm2 start` the whole ecosystem, never "start only if pas-api is missing".
    # The old conditional meant that once pas-api was running, apps ADDED to
    # ecosystem.config.js later (pas-ipcfg was) never got started — and `pm2 save` then
    # wrote a boot list without them. Every unit off the line would come up missing the
    # new service, and nothing would say so. `pm2 start` on already-running apps is a
    # no-op, so doing it unconditionally is both safe and correct.
    sudo -u "$PAS_USER" -H bash -lc "cd '$PAS_ROOT' && pm2 start ecosystem.config.js --update-env >/dev/null 2>&1 || true"
    sleep 2
    sudo -u "$PAS_USER" -H bash -lc "pm2 save"

    # Prove every app in ecosystem.config.js made it into the dump that PM2 resurrects
    # at boot. A silently-short list is the exact failure this guards against.
    sudo -u "$PAS_USER" -H bash -lc "python3 - <<'PY'
import json, re, sys, os
root = os.environ.get('PAS_ROOT', '$PAS_ROOT')
eco = open(os.path.join(root, 'ecosystem.config.js')).read()
want = set(re.findall(r\"name:\s*'([^']+)'\", eco))
dump = os.path.expanduser('~/.pm2/dump.pm2')
have = {p['name'] for p in json.load(open(dump))}
missing = want - have
for n in sorted(have):
    print('    pm2 boot list:', n)
if missing:
    print('  ERROR: these apps will NOT start after a reboot:', ', '.join(sorted(missing)))
    sys.exit(1)
print('  OK: all', len(want), 'ecosystem apps are in the PM2 boot list')
PY" || { echo "ERROR: PM2 boot list is incomplete — refusing to seal" >&2; exit 1; }
  else
    echo "WARN: pm2 not found for $PAS_USER"
  fi
fi

# --- 5. Dashboard standalone present ---
echo "[5/8] Checking dashboard standalone build"
if [[ ! -f "${PAS_ROOT}/pas-dashboard/.next/standalone/server.js" ]]; then
  echo "ERROR: dashboard not built. On the Pi run:" >&2
  echo "  cd ${PAS_ROOT}/pas-dashboard && npm ci && NODE_OPTIONS=--max-old-space-size=768 npm run build" >&2
  echo "  cp -r public .next/standalone/ && cp -r .next/static .next/standalone/.next/" >&2
  exit 1
fi
echo "  OK: standalone server.js present"

# --- 6. Factory DB defaults (ship with wizard open) ---
echo "[6/8] Database factory defaults"
if [[ "$LAB_MODE" -eq 1 ]]; then
  echo "  LAB mode: leaving setup_complete unchanged"
else
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "DRY: reset setup_complete=false, optional seed"
  else
    if docker exec pas-postgres pg_isready -U pas_admin -d pas_engine >/dev/null 2>&1; then

      # The image ships the whole Postgres volume, so anything left in these tables is
      # cloned onto every customer unit. That is not just untidy — the lab rows are real
      # officer PINs, real zone/SIP config and real call logs with names in them, landing
      # on someone else's hardware. A factory unit must arrive EMPTY and be filled in by
      # the site wizard.
      #
      # KEEP: ivr_scripts (product prompts, seeded by migrations), clients(id=1) and one
      #       bootstrap admin — the wizard needs a login to exist.
      # WIPE: everything that is site data.
      FACTORY_ADMIN_PASSWORD="${PAS_FACTORY_ADMIN_PASSWORD:-super_secret_password}"
      ADMIN_HASH=$("${PAS_ROOT}/pas-backend/venv/bin/python" -c \
        "import bcrypt,sys; print(bcrypt.hashpw(sys.argv[1].encode(), bcrypt.gensalt()).decode())" \
        "$FACTORY_ADMIN_PASSWORD" 2>/dev/null || true)
      if [[ -z "$ADMIN_HASH" ]]; then
        echo "ERROR: could not hash the factory admin password (venv/bcrypt missing)" >&2
        exit 1
      fi

      docker exec -i pas-postgres psql -U pas_admin -d pas_engine -v ON_ERROR_STOP=1 <<SQL
INSERT INTO system_settings (key, value) VALUES ('setup_complete', 'false')
ON CONFLICT (key) DO UPDATE SET value = 'false', updated_at = NOW();
INSERT INTO system_settings (key, value) VALUES ('amp_ip', '')
ON CONFLICT (key) DO UPDATE SET value = '', updated_at = NOW();

-- Dial-in number: ship the neutral default (kept in lock-step with the dialplan reset
-- in 6c below). The lab set a real number (write_dialplan_number wrote it to BOTH the
-- dialplan and this row); cloning it would make every unit answer on the lab's number
-- until the site changes it in the wizard.
INSERT INTO system_settings (key, value) VALUES ('ivr_dialin_number', '9090')
ON CONFLICT (key) DO UPDATE SET value = '9090', updated_at = NOW();

-- SECURITY, and it matters at fleet scale: never ship a shared secret.
-- If it survives the seal, EVERY unit off the line carries the SAME known secret — one
-- leaked device and anyone on any station's switch can re-address every PAS unit we have
-- ever shipped. With no row here the listener fails closed until the site sets its own.
DELETE FROM system_settings WHERE key = 'ip_config_secret';
DELETE FROM system_settings WHERE key = 'ntp_server';

-- Site data. RESTART IDENTITY so the customer's first zone is id=1, not id=37.
-- No CASCADE on purpose: if an unknown table references these, we want the seal to FAIL
-- loudly rather than silently truncate something we did not intend to.
TRUNCATE announcement_logs, passkeys, zones, service_uptime_daily RESTART IDENTITY;

-- One bootstrap admin, with a KNOWN factory password, so every unit off the line is
-- identical and the site can actually log in to run the wizard.
DELETE FROM admins WHERE username <> 'super_admin';
INSERT INTO admins (username, password_hash, role, client_id, is_active)
VALUES ('super_admin', '${ADMIN_HASH}', 'super_admin', 1, TRUE)
ON CONFLICT (username) DO UPDATE
  SET password_hash = EXCLUDED.password_hash, role = 'super_admin',
      client_id = 1, is_active = TRUE;
SQL
      echo "  setup_complete=false (customer wizard will run)"
      echo "  ip_config_secret CLEARED — units ship with the IP listener locked"
      echo "  site data WIPED: zones, passkeys (officer PINs), announcement_logs, uptime history"
      echo "  admin reset to super_admin / ${FACTORY_ADMIN_PASSWORD}  <-- ships on every unit; site must change it"
    else
      echo "WARN: postgres not ready — skip DB seal (volume will still ship as-is)"
    fi

    # Recorded announcements are audio files on the host, bind-mounted into the containers
    # (pas-backend/recordings -> /shared/recordings). They are lab recordings of real voices
    # and would ship inside the image. The IVR *prompt* WAVs are product audio and live in
    # the FreeSWITCH sounds dir — deliberately not touched here.
    if [[ -d "${PAS_ROOT}/pas-backend/recordings" ]]; then
      n=$(find "${PAS_ROOT}/pas-backend/recordings" -maxdepth 1 -name '*.wav' 2>/dev/null | wc -l | tr -d ' ')
      run "find '${PAS_ROOT}/pas-backend/recordings' -maxdepth 1 -name '*.wav' -delete"
      echo "  removed ${n} recorded announcement WAV(s)"
    fi
  fi
fi

# --- 6b. Factory network state (must not clone the lab Pi's addressing) ---
echo "[6b/8] Resetting network configuration for cloning"
if [[ "$LAB_MODE" -eq 1 ]]; then
  echo "  LAB mode: leaving network configuration alone"
elif [[ "$DRY_RUN" -eq 1 ]]; then
  echo "DRY: delete pas-net/pas-pending, restore DHCP, remove Wi-Fi profiles"
else
  # (a) A confirmed IP change leaves a static 'pas-net' profile behind. Clone that and
  #     EVERY unit boots on the same hard-coded address — guaranteed conflicts the moment
  #     two are on one station, and no DHCP to fall back to. Ship on DHCP; the site sets a
  #     static address later via Settings → Network or Hercules.
  for con in pas-pending pas-net; do
    if nmcli -t -f NAME connection show 2>/dev/null | grep -qx "$con"; then
      nmcli connection delete "$con" >/dev/null 2>&1 || true
      echo "  removed leftover '$con' profile (unit will ship on DHCP)"
    fi
  done
  rm -f /var/lib/pas/ip-pending.json /var/lib/pas/ip-net-backup

  # (b) Re-enable autoconnect on whatever wired profile remains — a previous confirm
  #     stands the original profile down, and a clone with NOTHING set to autoconnect
  #     comes up with no network at all.
  wired=$(nmcli -t -f NAME,TYPE connection show 2>/dev/null \
            | awk -F: '$2=="802-3-ethernet"{print $1}' \
            | grep -vE '^(docker0|br-|veth)' | head -1 || true)
  if [[ -n "$wired" ]]; then
    nmcli connection modify "$wired" connection.autoconnect yes >/dev/null 2>&1 || true
    echo "  '$wired' set to autoconnect (DHCP)"
  else
    echo "  WARN: no wired profile found — a clone may boot with no network"
  fi

  # (c) The lab's Wi-Fi profile stores the SSID and the PSK in PLAINTEXT, and it would be
  #     cloned onto every customer device. That ships our credentials to every site, and the
  #     units would keep hunting for a network that isn't there. Strip it.
  #     PAS_KEEP_WIFI=1 to override (you almost never want to).
  if [[ "${PAS_KEEP_WIFI:-0}" == "1" ]]; then
    echo "  PAS_KEEP_WIFI=1 — leaving Wi-Fi profiles in the image (credentials WILL ship)"
  else
    while read -r wifi; do
      [[ -n "$wifi" ]] || continue
      nmcli connection delete "$wifi" >/dev/null 2>&1 || true
      echo "  removed Wi-Fi profile '$wifi' (its password would otherwise ship in the image)"
    done < <(nmcli -t -f NAME,TYPE connection show 2>/dev/null | awk -F: '$2=="802-11-wireless"{print $1}')
    # NM on Bookworm/Trixie stores profiles as netplan YAML; make sure nothing lingers.
    rm -f /etc/netplan/*wlan* 2>/dev/null || true
    if grep -rlsi "psk\|password" /etc/netplan/ 2>/dev/null | grep -q .; then
      echo "  WARN: /etc/netplan still contains a credential — inspect before imaging:"
      grep -rlsi "psk\|password" /etc/netplan/ 2>/dev/null | sed 's/^/    /'
    fi
  fi
fi

# --- 6c. Factory dial-in number (must not clone the lab's number) ---
# A site sets its real dial-in number in the wizard (write_dialplan_number rewrites BOTH
# the dialplan and system_settings.ivr_dialin_number, reset to 9090 in section 6 above).
# The dialplan file is bind-mounted into FreeSWITCH, so cloning it would make every unit
# answer on the lab's number until the site changes it. Reset the single numeric entry.
echo "[6c/8] Resetting IVR dial-in number to factory default (9090)"
IVR_XML="${PAS_ROOT}/pas-backend/config/freeswitch/pas_ivr.xml"
if [[ "$LAB_MODE" -eq 1 ]]; then
  echo "  LAB mode: leaving dial-in number as-is"
elif [[ ! -f "$IVR_XML" ]]; then
  echo "  WARN: $IVR_XML missing — cannot reset dial-in number"
elif [[ "$DRY_RUN" -eq 1 ]]; then
  echo "DRY: reset dialplan destination_number to ^9090\$"
else
  cur=$(grep -oE 'expression="\^[0-9]+' "$IVR_XML" | grep -oE '[0-9]+' | head -1 || true)
  sed -i -E 's/(field="destination_number" expression=")\^[0-9]+\$/\1^9090$/' "$IVR_XML"
  echo "  dial-in number reset to 9090 (was ${cur:-unknown})"
fi

# --- 7. Clean machine-specific / noisy state (safe for clone) ---
echo "[7/8] Cleaning logs and volatile state"
run "truncate -s 0 /var/log/pas/boot.log 2>/dev/null || true"
run "rm -f /var/lib/pas/boot-status"
run "journalctl --rotate 2>/dev/null || true"
run "journalctl --vacuum-time=1s 2>/dev/null || true"
# Drop shell history for pas user
run "rm -f /home/${PAS_USER}/.bash_history /home/${PAS_USER}/.zsh_history 2>/dev/null || true"
run "rm -rf /home/${PAS_USER}/.cache/pip 2>/dev/null || true"
# Clear temp
run "rm -rf /tmp/pas-* /tmp/npm-* 2>/dev/null || true"

# --- SSH always on for appliance images (lab + factory) ---
# Do NOT delete host keys during seal without a verified sshd restart; that
# left headless units unreachable. Identity regen is optional and off by default
# (PAS_REGEN_IDENTITY=1 to enable the safer firstboot script).
echo "[7b/8] Ensuring SSH is enabled for golden image"
run "ssh-keygen -A || true"
run "mkdir -p /etc/ssh/sshd_config.d"
if [[ "$DRY_RUN" -eq 0 ]]; then
  cat > /etc/ssh/sshd_config.d/99-pas-lab.conf <<'EOF'
PasswordAuthentication yes
PubkeyAuthentication yes
EOF
  systemctl unmask ssh 2>/dev/null || true
  systemctl enable ssh 2>/dev/null || systemctl enable sshd 2>/dev/null || true
  systemctl enable ssh.socket 2>/dev/null || true
  systemctl restart ssh 2>/dev/null || systemctl restart sshd 2>/dev/null || true
  # Boot-partition enable flag (survives when FAT is present)
  for boot in /boot/firmware /boot; do
    if [[ -d "$boot" ]]; then
      touch "$boot/ssh" 2>/dev/null || true
    fi
  done
fi
# Clear any prior identity flag so clones do not re-enter the broken path
run "install -d -m 755 /var/lib/pas"
run "rm -f /var/lib/pas/needs-firstboot-identity"
run "systemctl disable pas-firstboot-identity.service 2>/dev/null || true"
run "rm -f /etc/systemd/system/multi-user.target.wants/pas-firstboot-identity.service 2>/dev/null || true"

if [[ "${PAS_REGEN_IDENTITY:-0}" == "1" ]]; then
  echo "  PAS_REGEN_IDENTITY=1 — installing safer identity firstboot"
  run "touch /var/lib/pas/needs-firstboot-identity"
  if [[ -f "${PAS_ROOT}/deploy/factory/pas-firstboot-identity.sh" ]]; then
    run "install -o root -g root -m 755 '${PAS_ROOT}/deploy/factory/pas-firstboot-identity.sh' /usr/local/sbin/pas-firstboot-identity.sh"
  fi
  if [[ -f "${PAS_ROOT}/deploy/factory/pas-firstboot-identity.service" ]]; then
    run "install -o root -g root -m 644 '${PAS_ROOT}/deploy/factory/pas-firstboot-identity.service' /etc/systemd/system/pas-firstboot-identity.service"
    run "systemctl daemon-reload"
    run "systemctl enable pas-firstboot-identity.service"
  fi
else
  echo "  identity firstboot OFF (SSH stays as sealed; set PAS_REGEN_IDENTITY=1 if needed)"
fi

# --- 8. Final checks ---
echo "[8/8] Final checks"
if [[ "$DRY_RUN" -eq 0 ]]; then
  systemctl is-enabled pas-boot.service >/dev/null && echo "  pas-boot: enabled" || echo "  WARN: pas-boot not enabled"
  systemctl is-enabled docker.service >/dev/null && echo "  docker: enabled" || true

  # Gate the seal on the things that are invisible until it is too late — i.e. until a
  # customer has the unit and it does not work, or works for the wrong person.
  if [[ "$LAB_MODE" -eq 0 ]]; then
    echo
    echo "  Factory safety checks:"
    fail=0

    [[ -x /usr/local/sbin/pas-set-ip.sh ]] \
      && echo "    ✓ IP helper installed" \
      || { echo "    ✗ IP helper MISSING — units cannot change their address"; fail=1; }

    [[ -f /etc/sudoers.d/pas-ip ]] \
      && echo "    ✓ sudoers grant present" \
      || { echo "    ✗ sudoers grant MISSING — IP change will fail on every unit"; fail=1; }

    secret=$(docker exec pas-postgres psql -U pas_admin -d pas_engine -tAc \
             "SELECT COALESCE((SELECT value FROM system_settings WHERE key='ip_config_secret'),'');" 2>/dev/null || echo "?")
    [[ -z "$secret" ]] \
      && echo "    ✓ no shared secret baked in (listener ships locked)" \
      || { echo "    ✗ ip_config_secret IS SET — every shipped unit would share it. ABORT."; fail=1; }

    # A unit must arrive with no site data. Anything here is the LAB's — real officer PINs,
    # real zone/SIP config, real call logs with names — cloned onto a customer's hardware.
    for tbl in zones passkeys announcement_logs service_uptime_daily; do
      n=$(docker exec pas-postgres psql -U pas_admin -d pas_engine -tAc \
          "SELECT count(*) FROM ${tbl};" 2>/dev/null || echo "?")
      if [[ "$n" == "0" ]]; then
        echo "    ✓ ${tbl} empty"
      else
        echo "    ✗ ${tbl} has ${n} row(s) — lab data would ship on every unit. ABORT."
        fail=1
      fi
    done

    nrec=$(find "${PAS_ROOT}/pas-backend/recordings" -maxdepth 1 -name '*.wav' 2>/dev/null | wc -l | tr -d ' ')
    [[ "$nrec" == "0" ]] \
      && echo "    ✓ no recorded announcements in the image" \
      || { echo "    ✗ ${nrec} recorded announcement WAV(s) would ship. ABORT."; fail=1; }

    # IVR PROMPTS. These WAVs are gitignored, so a fresh clone has none and the IVR plays
    # SILENCE — the "audio not playing in the IVR" fault. Refuse to seal an image whose
    # prompts are missing or zero-byte. Generate them first:
    #   cd pas-backend && source venv/bin/activate
    #   bash scripts/download_piper_voices.sh models/piper
    #   python3 scripts/generate_ivr_prompts.py     (or generate_default_prompts.py)
    SOUNDS="${PAS_ROOT}/pas-backend/config/freeswitch/sounds/custom"
    missing_prompts=""
    for w in welcome zone_selection action_menu recording_prompt confirmation \
             invalid_pin invalid_zone invalid_choice goodbye broadcast_start; do
      f="${SOUNDS}/${w}.wav"
      if [[ ! -s "$f" ]]; then missing_prompts="${missing_prompts} ${w}"; fi
    done
    if [[ -z "$missing_prompts" ]]; then
      echo "    ✓ IVR prompt WAVs present and non-empty"
    else
      echo "    ✗ IVR prompt WAV(s) missing/empty:${missing_prompts} — the IVR would play SILENCE. ABORT."
      echo "      fix: cd pas-backend && source venv/bin/activate && \\"
      echo "           bash scripts/download_piper_voices.sh models/piper && \\"
      echo "           python3 scripts/generate_ivr_prompts.py"
      fail=1
    fi

    # The LED daemon degrades to a fake LED when it cannot reach GPIO, and says nothing.
    # A unit shipped like that has four dead LEDs, a process PM2 calls `online`, and no
    # symptom until a customer notices the panel never lights. Refuse to build it.
    if python3 -c "import gpiozero, lgpio" >/dev/null 2>&1; then
      echo "    ✓ GPIO available (status LEDs will work)"
    else
      echo "    ✗ gpiozero/lgpio MISSING — every status LED would be dead on every unit. ABORT."
      echo "      fix: apt-get install -y python3-gpiozero python3-lgpio"
      fail=1
    fi
    if grep -q "interpreter: 'python3'" "${PAS_ROOT}/ecosystem.config.js" 2>/dev/null; then
      echo "    ✓ pas-led runs under the system python3 (it cannot see GPIO from the venv)"
    else
      echo "    ✗ pas-led is not on the system python3 — it will run in MOCK mode. ABORT."
      fail=1
    fi

    if nmcli -t -f NAME connection show 2>/dev/null | grep -qxE 'pas-net|pas-pending'; then
      echo "    ✗ a static pas-net/pas-pending profile would be cloned onto every unit. ABORT."
      fail=1
    else
      echo "    ✓ no static IP profile to clone (units ship on DHCP)"
    fi

    if nmcli -t -f TYPE connection show 2>/dev/null | grep -qx '802-11-wireless'; then
      echo "    ✗ a Wi-Fi profile (with its password) would ship in the image. ABORT."
      fail=1
    else
      echo "    ✓ no Wi-Fi credentials in the image"
    fi

    if [[ "$fail" -ne 0 ]]; then
      echo
      echo "REFUSING TO SEAL — fix the items marked ✗ above." >&2
      exit 1
    fi
  fi

  echo
  cat /etc/pas-release
  echo
  echo "Disk usage (root):"
  df -h / | tail -1
fi

echo
echo "=== Golden prepare complete (v${VERSION}) ==="
if [[ "$LAB_MODE" -eq 0 ]]; then
  echo "Next steps for imaging:"
  echo "  1. sudo poweroff"
  echo "  2. Move SD/NVMe to the imaging PC"
  echo "  3. Capture with deploy/factory/capture-image.sh (or Pi Imager custom later)"
  echo "  4. Flash copies with Raspberry Pi Imager → Use custom"
fi
