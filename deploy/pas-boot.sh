#!/usr/bin/env bash
#
# pas-boot.sh — bring the PAS appliance stack up after power-on (or recovery).
#
# Idempotent: safe on every boot and when run manually:
#   sudo systemctl start pas-boot
#   # or, as the pas user with docker group:
#   /usr/local/sbin/pas-boot.sh
#
# Order:
#   1. Wait for Docker daemon
#   2. docker compose up -d  (postgres, redis, freeswitch, ivr-listener)
#   3. Wait for Postgres readiness
#   4. Start/resurrect PM2 host processes (pas-api, pas-dashboard, pas-led)
#   5. Soft-wait for API /ready (does not hard-fail the unit if slow)
#
# Install via:  deploy/install-pas-boot.sh
#
set -u

PAS_ROOT="${PAS_ROOT:-/home/ads/pas-engine}"
PAS_USER="${PAS_USER:-ads}"
COMPOSE_FILE="${PAS_ROOT}/pas-backend/docker/docker-compose.yml"
ECOSYSTEM="${PAS_ROOT}/ecosystem.config.js"
LOG_DIR="${PAS_LOG_DIR:-/var/log/pas}"
STATUS_FILE="${PAS_STATUS_FILE:-/var/lib/pas/boot-status}"
API_READY_URL="${PAS_API_READY_URL:-http://127.0.0.1:8000/ready}"

mkdir -p "$LOG_DIR" 2>/dev/null || true
mkdir -p "$(dirname "$STATUS_FILE")" 2>/dev/null || true

log() {
  local line="[pas-boot $(date -Is)] $*"
  echo "$line"
  if [[ -w "$LOG_DIR" ]] || mkdir -p "$LOG_DIR" 2>/dev/null; then
    echo "$line" >> "${LOG_DIR}/boot.log" 2>/dev/null || true
  fi
}

write_status() {
  local state="$1"
  local detail="${2:-}"
  {
    echo "state=${state}"
    echo "time=$(date -Is)"
    echo "detail=${detail}"
    echo "pas_root=${PAS_ROOT}"
  } > "${STATUS_FILE}.tmp" 2>/dev/null && mv -f "${STATUS_FILE}.tmp" "$STATUS_FILE" 2>/dev/null || true
}

fail() {
  log "ERROR: $*"
  write_status "failed" "$*"
  exit 1
}

require_paths() {
  [[ -d "$PAS_ROOT" ]] || fail "PAS_ROOT not found: $PAS_ROOT"
  [[ -f "$COMPOSE_FILE" ]] || fail "Compose file missing: $COMPOSE_FILE"
  [[ -f "$ECOSYSTEM" ]] || fail "ecosystem.config.js missing: $ECOSYSTEM"
  command -v docker >/dev/null 2>&1 || fail "docker not installed"
}

wait_for_docker() {
  log "Waiting for Docker daemon..."
  local i
  for i in $(seq 1 90); do
    if docker info >/dev/null 2>&1; then
      log "Docker is ready (attempt ${i})"
      return 0
    fi
    sleep 2
  done
  fail "Docker daemon not ready after ~3 minutes"
}

compose_up() {
  log "Starting Docker compose stack..."
  # No --build on boot: factory images ship with images already present.
  # Building here would require network and can OOM a 4GB Pi at cold boot.
  if ! docker compose -f "$COMPOSE_FILE" up -d --remove-orphans; then
    fail "docker compose up failed (are images present? run compose build once at factory)"
  fi
  log "Compose up requested"
}

wait_for_postgres() {
  log "Waiting for Postgres..."
  local i
  for i in $(seq 1 60); do
    if docker exec pas-postgres pg_isready -U pas_admin -d pas_engine >/dev/null 2>&1; then
      log "Postgres ready (attempt ${i})"
      return 0
    fi
    sleep 2
  done
  fail "Postgres not ready after ~2 minutes"
}

start_pm2() {
  log "Starting PM2 host processes..."
  export HOME="${HOME:-/home/${PAS_USER}}"
  export PM2_HOME="${PM2_HOME:-${HOME}/.pm2}"

  if ! command -v pm2 >/dev/null 2>&1; then
    fail "pm2 not found in PATH (install with: npm install -g pm2)"
  fi

  # Prefer resurrect of last saved process list; fall back to ecosystem.
  if [[ -f "${PM2_HOME}/dump.pm2" ]]; then
    if pm2 resurrect >/dev/null 2>&1; then
      log "PM2 resurrected from dump"
    else
      log "PM2 resurrect failed — starting ecosystem.config.js"
      pm2 start "$ECOSYSTEM" || fail "pm2 start ecosystem failed"
      pm2 save || true
    fi
  else
    log "No PM2 dump — starting ecosystem.config.js"
    pm2 start "$ECOSYSTEM" || fail "pm2 start ecosystem failed"
    pm2 save || true
  fi

  # Ensure the three named apps are online (handles partial dump / name drift).
  local app
  for app in pas-api pas-dashboard pas-led; do
    if ! pm2 describe "$app" >/dev/null 2>&1; then
      log "PM2 app missing (${app}) — re-starting full ecosystem"
      pm2 start "$ECOSYSTEM" || true
      pm2 save || true
      break
    fi
  done

  pm2 ping >/dev/null 2>&1 || fail "PM2 daemon not responding"
  log "PM2 status:"
  pm2 jlist >/dev/null 2>&1 && pm2 status || true
}

wait_for_api() {
  log "Waiting for API ready (${API_READY_URL})..."
  local i code
  for i in $(seq 1 45); do
    code=$(curl -sS -o /dev/null -w '%{http_code}' --connect-timeout 2 "$API_READY_URL" 2>/dev/null || echo 000)
    if [[ "$code" == "200" ]]; then
      log "API ready (HTTP 200, attempt ${i})"
      return 0
    fi
    sleep 2
  done
  log "WARNING: API not ready after ~90s (containers/PM2 may still be warming). Check: pm2 logs pas-api"
  return 0
}

main() {
  log "=== PAS boot start (root=${PAS_ROOT}) ==="
  write_status "starting" "boot sequence"
  require_paths
  wait_for_docker
  compose_up
  wait_for_postgres
  start_pm2
  wait_for_api
  write_status "ok" "stack up"
  log "=== PAS boot complete ==="
}

main "$@"
