#!/usr/bin/env bash
#
# pas-set-ntp.sh — point the Pi's system clock at a given NTP server
# (e.g. the station master clock). Called by the PAS API when an admin sets the
# time source from the dashboard Settings page.
#
# The API runs as the unprivileged 'ads' user, so this must run via sudo. Grant
# exactly that one command, no password, by adding a sudoers drop-in on the Pi:
#
#     # /etc/sudoers.d/pas-ntp   (edit with: sudo visudo -f /etc/sudoers.d/pas-ntp)
#     ads ALL=(root) NOPASSWD: /usr/local/sbin/pas-set-ntp.sh
#
# Install the script itself as ROOT-owned and NOT writable by 'ads' (otherwise
# 'ads' could rewrite it and escalate):
#
#     sudo install -o root -g root -m 755 deploy/pas-set-ntp.sh /usr/local/sbin/pas-set-ntp.sh
#
# Usage: pas-set-ntp.sh <ntp-server-ip-or-hostname>
#
set -euo pipefail

SERVER="${1:-}"

# Strict validation (defence in depth — the API validates too). Accept an IPv4
# address or a hostname/FQDN only; reject anything that could carry shell/arg
# injection through the sudo boundary.
ipv4='^([0-9]{1,3}\.){3}[0-9]{1,3}$'
host='^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$'
if [[ ! "$SERVER" =~ $ipv4 && ! "$SERVER" =~ $host ]]; then
    echo "ERROR: invalid NTP server '$SERVER'" >&2
    exit 2
fi

if command -v chronyc >/dev/null 2>&1 \
   && systemctl list-unit-files 2>/dev/null | grep -Eq '^chrony(d)?\.service'; then
    # chrony
    mkdir -p /etc/chrony/conf.d
    printf 'server %s iburst\n' "$SERVER" > /etc/chrony/conf.d/pas-ntp.conf
    systemctl restart chrony 2>/dev/null || systemctl restart chronyd
    echo "OK: chrony time source set to $SERVER"
else
    # systemd-timesyncd (Raspberry Pi OS default)
    mkdir -p /etc/systemd/timesyncd.conf.d
    printf '[Time]\nNTP=%s\n' "$SERVER" > /etc/systemd/timesyncd.conf.d/pas-ntp.conf
    timedatectl set-ntp true
    systemctl restart systemd-timesyncd
    echo "OK: systemd-timesyncd time source set to $SERVER"
fi
