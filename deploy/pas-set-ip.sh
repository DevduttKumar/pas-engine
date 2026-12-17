#!/usr/bin/env bash
#
# pas-set-ip.sh — change the Pi's static IPv4 address with a staged, revertible apply.
#
# Called by the PAS IP-config daemon (services/ip_config_listener.py), which runs as
# the unprivileged 'ads' user, so this must run via sudo. Grant exactly this one
# command, no password, with a sudoers drop-in on the Pi:
#
#     # /etc/sudoers.d/pas-ip   (edit with: sudo visudo -f /etc/sudoers.d/pas-ip)
#     ads ALL=(root) NOPASSWD: /usr/local/sbin/pas-set-ip.sh
#
# Install ROOT-owned and NOT writable by 'ads' (otherwise 'ads' could rewrite it and
# escalate to root):
#
#     sudo install -o root -g root -m 755 deploy/pas-set-ip.sh /usr/local/sbin/pas-set-ip.sh
#     sudo install -d -o ads -g ads -m 755 /var/lib/pas
#
# Raspberry Pi OS Bookworm manages the network with NetworkManager, so everything
# below is nmcli. It will NOT work on the older dhcpcd-based releases.
#
# ---------------------------------------------------------------------------
# The safety model
# ---------------------------------------------------------------------------
# Changing a remote box's IP is the classic way to lose it. Three things keep that
# from happening, and all three matter:
#
#   1. The current connection profile is never modified. The new address goes into a
#      SEPARATE profile ('pas-pending'), so reverting is just "activate the old
#      profile again" — there is no half-written config to recover from.
#   2. The old profile keeps autoconnect=yes until the change is confirmed. A power
#      cut during the pending window therefore boots straight back onto the old,
#      known-good address, with no help from our daemon.
#   3. The caller (the daemon) holds a revert timer. No confirmation, no keep.
#
# 'revert' is idempotent on purpose: it is called from crash-recovery paths where the
# box may already be back on the old address.
#
# Usage:
#   pas-set-ip.sh [--iface eth0] status
#   pas-set-ip.sh [--iface eth0] stage <ip> <prefix 1-32> <gateway> [dns]
#   pas-set-ip.sh [--iface eth0] confirm
#   pas-set-ip.sh [--iface eth0] revert
#
# Exit codes: 0 ok · 2 bad args · 3 address already in use · 4 unsupported host
#
set -euo pipefail

STATE_DIR="${PAS_IP_STATE_DIR:-/var/lib/pas}"
BACKUP="$STATE_DIR/ip-net-backup"     # holds the UUID of the profile we displaced
PENDING_CON="pas-pending"             # staged, not-yet-confirmed profile
PERSISTENT_CON="pas-net"              # what a confirmed profile gets renamed to

# $1 = message, $2 = exit code. Note "$1", NOT "$*": the exit code is an argument too, and
# "$*" would paste it onto the end of the message the operator reads.
die() { echo "ERROR: $1" >&2; exit "${2:-1}"; }

command -v nmcli >/dev/null 2>&1 \
    || die "nmcli not found — this helper requires NetworkManager (Raspberry Pi OS Bookworm or newer)" 4

# The interface carrying the default route, else the first ethernet device.
#
# `--iface eth0` overrides it, and on a multi-homed Pi you almost certainly want to: if
# the box is reachable over Wi-Fi, wlan0 holds the default route and would be picked
# instead of the wired interface you meant.
#
# This is an ARGUMENT and not an environment variable on purpose. sudo's default
# env_reset drops the caller's environment, so a PAS_NET_IFACE exported next to the
# daemon would never survive the sudo boundary — it would look configured and do nothing.
detect_iface() {
    if [[ -n "$IFACE_OVERRIDE" ]]; then
        echo "$IFACE_OVERRIDE"
        return
    fi
    # NOTE: every pipeline below is `|| true`-guarded. With `set -o pipefail`, a failing
    # nmcli/ip inside a command substitution would abort the whole script — and an abort
    # part-way through `stage` or `revert` is how a device ends up unreachable.
    local dev
    dev=$(ip -4 route show default 2>/dev/null | awk '{print $5; exit}' || true)
    if [[ -n "$dev" && ! "$dev" =~ ^(veth|docker|br-|virbr) ]]; then
        echo "$dev"
        return
    fi
    # Fallback: first REAL ethernet device. The exclusions are not cosmetic — on a Docker
    # host (this one runs postgres/redis/freeswitch in containers) nmcli reports every
    # veth pair and bridge as type "ethernet". Without the filter this fallback could
    # pick a container veth and reconfigure that instead of the physical NIC, and it
    # would do so precisely when there is no default route — i.e. when the network is
    # already broken and someone is using the broadcast rescue path to fix it.
    nmcli -t -f DEVICE,TYPE device 2>/dev/null \
        | awk -F: '$2=="ethernet" && $1 !~ /^(veth|docker|br-|virbr)/ {print $1; exit}' || true
}

# UUID of the profile currently active on $1, if any.
active_uuid_on() {
    nmcli -t -f UUID,DEVICE connection show --active 2>/dev/null \
        | awk -F: -v d="$1" '$2==d{print $1; exit}' || true
}

con_name_of() {
    nmcli -t -f connection.id connection show uuid "$1" 2>/dev/null | cut -d: -f2- || true
}

con_exists() {
    [[ -n "$1" ]] || return 1
    nmcli -t -f UUID connection show 2>/dev/null | grep -qx "$1"
}

# A shape check ('four dot-separated numbers') is not enough: 999.1.1.1 has the right
# shape and is not an address. Octets must be in range, and leading zeros are rejected
# because 010 is read as octal by some tools and as ten by others.
valid_ipv4() {
    local ip="$1" octet
    [[ "$ip" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
    for octet in "${BASH_REMATCH[@]:1:4}"; do
        if [[ "$octet" =~ ^0[0-9] ]]; then return 1; fi
        if (( 10#$octet > 255 )); then return 1; fi
    done
    return 0
}

IFACE_OVERRIDE=""
while [[ "${1:-}" == --* ]]; do
    case "$1" in
        --iface)
            IFACE_OVERRIDE="${2:-}"
            [[ "$IFACE_OVERRIDE" =~ ^[A-Za-z0-9._-]{1,15}$ ]] \
                || die "invalid interface name '$IFACE_OVERRIDE'" 2
            shift 2
            ;;
        *) die "unknown option '$1'" 2 ;;
    esac
done

IFACE=$(detect_iface)
[[ -n "$IFACE" ]] || die "could not determine a network interface" 4

CMD="${1:-}"

case "$CMD" in

# --------------------------------------------------------------------------- #
status)
    # Read-only; safe to call without sudo. Emits JSON for the daemon to parse.
    ip4=$(nmcli -t -f IP4.ADDRESS device show "$IFACE" 2>/dev/null | head -1 | cut -d: -f2- || true)
    gw=$(nmcli -t -f IP4.GATEWAY device show "$IFACE" 2>/dev/null | head -1 | cut -d: -f2- || true)
    uuid=$(active_uuid_on "$IFACE")
    method=""
    con=""
    if [[ -n "$uuid" ]]; then
        con=$(con_name_of "$uuid")
        method=$(nmcli -t -f ipv4.method connection show uuid "$uuid" 2>/dev/null | cut -d: -f2- || true)
    fi
    staged=false
    if nmcli -t -f NAME connection show 2>/dev/null | grep -qx "$PENDING_CON"; then
        staged=true
    fi
    printf '{"iface":"%s","address":"%s","gateway":"%s","connection":"%s","method":"%s","staged":%s}\n' \
        "$IFACE" "${ip4:-}" "${gw:-}" "${con:-}" "${method:-}" "$staged"
    ;;

# --------------------------------------------------------------------------- #
stage)
    IP="${2:-}"; PREFIX="${3:-}"; GW="${4:-}"; DNS="${5:-}"

    # Defence in depth — the daemon validates too, but this is the sudo boundary and
    # these values are about to become shell/nmcli arguments.
    valid_ipv4 "$IP" || die "invalid IP '$IP'" 2
    valid_ipv4 "$GW" || die "invalid gateway '$GW'" 2
    [[ "$PREFIX" =~ ^[0-9]{1,2}$ ]] || die "invalid prefix '$PREFIX' (expected 1-32)" 2
    (( 10#$PREFIX >= 1 && 10#$PREFIX <= 32 )) || die "invalid prefix '$PREFIX' (expected 1-32)" 2
    if [[ -n "$DNS" ]]; then
        valid_ipv4 "$DNS" || die "invalid DNS '$DNS'" 2
    else
        DNS="$GW"   # a station LAN's gateway is almost always its resolver too
    fi

    OLD_UUID=$(active_uuid_on "$IFACE")
    [[ -n "$OLD_UUID" ]] || die "no active connection on $IFACE — refusing to stage a change we cannot revert" 4

    # Refuse to stack a second change on top of an unconfirmed one.
    if [[ "$(con_name_of "$OLD_UUID")" == "$PENDING_CON" ]]; then
        die "a staged change is already active and unconfirmed — confirm or revert first" 2
    fi

    mkdir -p "$STATE_DIR"
    printf '%s\n' "$OLD_UUID" > "$BACKUP"

    # Clear any leftover pending profile from an earlier run.
    nmcli connection delete "$PENDING_CON" >/dev/null 2>&1 || true

    # autoconnect=no is the power-cut safety net: until 'confirm' flips it, a reboot
    # comes back on the old profile.
    nmcli connection add \
        type ethernet ifname "$IFACE" con-name "$PENDING_CON" \
        ipv4.method manual \
        ipv4.addresses "$IP/$PREFIX" \
        ipv4.gateway "$GW" \
        ipv4.dns "$DNS" \
        connection.autoconnect no >/dev/null \
        || die "failed to create the staged connection profile" 1

    # Duplicate-address detection. Two devices silently sharing an IP produces
    # intermittent failures nobody traces back to this change, so refuse up front.
    # Best-effort: skip (with a warning) if iputils-arping isn't installed.
    if command -v arping >/dev/null 2>&1; then
        if ! arping -D -q -c 2 -w 3 -I "$IFACE" "$IP" >/dev/null 2>&1; then
            nmcli connection delete "$PENDING_CON" >/dev/null 2>&1 || true
            rm -f "$BACKUP"
            die "$IP is already in use on this network (ARP probe got a reply)" 3
        fi
    else
        echo "WARN: arping not installed; skipping duplicate-address check (apt install iputils-arping)" >&2
    fi

    # The moment this lands, the caller's session dies. That is expected — the caller
    # must have already told the operator a confirmation is required.
    nmcli connection up "$PENDING_CON" >/dev/null 2>&1 \
        || { nmcli connection delete "$PENDING_CON" >/dev/null 2>&1 || true
             rm -f "$BACKUP"
             die "failed to activate $IP/$PREFIX on $IFACE" 1; }

    echo "OK: staged $IP/$PREFIX gw $GW on $IFACE (unconfirmed)"
    ;;

# --------------------------------------------------------------------------- #
confirm)
    [[ -f "$BACKUP" ]] || die "nothing staged to confirm" 2
    OLD_UUID=$(cat "$BACKUP")

    if ! nmcli -t -f NAME connection show 2>/dev/null | grep -qx "$PENDING_CON"; then
        die "the staged profile is gone — nothing to confirm" 2
    fi

    # Make it the boot default.
    nmcli connection modify "$PENDING_CON" connection.autoconnect yes >/dev/null

    # Stand the old profile down. If it was one of OURS from a previous confirmed
    # change, delete it; if it was the operator's original ('Wired connection 1',
    # 'preconfigured', …) keep it as a fallback and merely stop it autoconnecting.
    if [[ -n "$OLD_UUID" ]] && con_exists "$OLD_UUID"; then
        if [[ "$(con_name_of "$OLD_UUID")" == "$PERSISTENT_CON" ]]; then
            nmcli connection delete uuid "$OLD_UUID" >/dev/null 2>&1 || true
        else
            nmcli connection modify uuid "$OLD_UUID" connection.autoconnect no >/dev/null 2>&1 || true
        fi
    fi

    # Free the 'pas-pending' name for the next change.
    nmcli connection modify "$PENDING_CON" connection.id "$PERSISTENT_CON" >/dev/null

    rm -f "$BACKUP"
    echo "OK: address confirmed and made permanent"
    ;;

# --------------------------------------------------------------------------- #
revert)
    # Idempotent: called from crash recovery, where the box may already be back on
    # the old address. Getting to the old profile is what matters, not how.
    if [[ ! -f "$BACKUP" ]]; then
        nmcli connection delete "$PENDING_CON" >/dev/null 2>&1 || true
        echo "OK: nothing staged; already on the saved address"
        exit 0
    fi
    OLD_UUID=$(cat "$BACKUP")

    if [[ -z "$OLD_UUID" ]] || ! con_exists "$OLD_UUID"; then
        rm -f "$BACKUP"
        die "the previous connection profile no longer exists — cannot revert automatically" 1
    fi

    nmcli connection up uuid "$OLD_UUID" >/dev/null 2>&1 \
        || die "failed to reactivate the previous connection profile" 1
    nmcli connection delete "$PENDING_CON" >/dev/null 2>&1 || true
    rm -f "$BACKUP"
    echo "OK: reverted to the previous address"
    ;;

# --------------------------------------------------------------------------- #
*)
    die "usage: pas-set-ip.sh [--iface NAME] {status|stage <ip> <prefix> <gateway> [dns]|confirm|revert}" 2
    ;;
esac
