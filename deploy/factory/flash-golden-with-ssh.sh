#!/usr/bin/env bash
#
# flash-golden-with-ssh.sh — erase SD, write golden image, force SSH always on.
#
# Run on Mac (Pi powered OFF, SD inserted):
#
#   bash deploy/factory/flash-golden-with-ssh.sh \
#     ~/releases/pas-engine-pi5-v1.1.0.img.xz \
#     /dev/disk4
#
# What it does:
#   1. Unmounts and writes the full .img/.img.xz to the card (ERASES everything)
#   2. Mounts bootfs → empty "ssh" enable file
#   3. Patches rootfs so clone identity script cannot break sshd again:
#        - removes /var/lib/pas/needs-firstboot-identity
#        - removes pas-firstboot-identity enable symlink
#        - installs /usr/local/sbin/p.sh + @reboot cron to enable ssh once
#   4. Ejects the card
#
# Requires: xz, e2fsprogs (debugfs), sudo, Terminal Full Disk Access
#
set -euo pipefail

IMG="${1:-$HOME/releases/pas-engine-pi5-v1.1.0.img.xz}"
DISK="${2:-}"

DEBUGFS=""
for c in /opt/homebrew/opt/e2fsprogs/sbin/debugfs /usr/local/opt/e2fsprogs/sbin/debugfs; do
  [[ -x "$c" ]] && DEBUGFS="$c" && break
done
[[ -n "$DEBUGFS" ]] || { echo "brew install e2fsprogs" >&2; exit 1; }
command -v xz >/dev/null || { echo "xz required" >&2; exit 1; }

find_pi_disk() {
  diskutil list external physical 2>/dev/null | awk '
    /^\/dev\/disk[0-9]+/ { disk=$1 }
    /bootfs|Windows_FAT_32|Linux/ { if (disk != "") print disk; disk="" }
  ' | sort -u | head -1
}

if [[ -z "$DISK" ]]; then
  DISK=$(find_pi_disk || true)
fi
[[ -n "$DISK" ]] || { echo "No SD card found" >&2; exit 1; }
[[ -f "$IMG" ]] || { echo "Image not found: $IMG" >&2; exit 1; }

DISK="/dev/$(basename "$DISK" | sed 's/^r//')"
RDISK=$(echo "$DISK" | sed 's|/disk|/rdisk|')

echo "============================================================"
echo "  ERASE + FLASH golden image with SSH forced ON"
echo "============================================================"
echo "  Image: $IMG"
echo "  Disk:  $DISK ($(diskutil info "$DISK" 2>/dev/null | awk -F': ' '/Disk Size/{print $2; exit}'))"
echo "============================================================"
echo
echo "THIS ERASES ALL DATA ON $DISK"
read -r -p "Type ERASE to continue: " conf
[[ "$conf" == "ERASE" ]] || { echo "Aborted"; exit 1; }

echo
echo "[1/4] Unmount + write image (10–40 min)..."
diskutil unmountDisk force "$DISK" || true
sleep 1

if [[ "$IMG" == *.xz ]]; then
  xz -dc "$IMG" | sudo dd of="$RDISK" bs=4m
else
  sudo dd if="$IMG" of="$RDISK" bs=4m
fi
sync
echo "  write complete"

echo
echo "[2/4] Enable SSH flag on boot partition..."
sleep 2
diskutil mountDisk "$DISK" 2>/dev/null || true
sleep 2
BOOT=""
for cand in /Volumes/bootfs /Volumes/boot /Volumes/BOOT; do
  [[ -d "$cand" ]] && BOOT="$cand" && break
done
if [[ -z "$BOOT" ]]; then
  for cand in /Volumes/*; do
    [[ -f "${cand}/cmdline.txt" || -f "${cand}/config.txt" ]] && BOOT="$cand" && break
  done
fi
if [[ -n "$BOOT" ]]; then
  touch "$BOOT/ssh"
  # Clean any leftover recovery hooks
  if [[ -f "$BOOT/cmdline.txt" ]]; then
    line=$(tr -d '\n' < "$BOOT/cmdline.txt")
    line=$(echo "$line" | sed -E 's/ *systemd\.run[^ ]*//g; s/  +/ /g; s/[[:space:]]+$//')
    printf '%s\n' "$line" > "$BOOT/cmdline.txt"
  fi
  rm -f "$BOOT/pas-fix-ssh.sh" 2>/dev/null || true
  echo "  wrote $BOOT/ssh"
else
  echo "  WARN: boot volume not mounted — continue rootfs patch anyway"
fi
sync

echo
echo "[3/4] Patch rootfs: disable broken identity firstboot + ensure SSH enable..."
diskutil unmountDisk force "$DISK" || true
sleep 1
ROOT_RAW="${RDISK}s2"
[[ -e "$ROOT_RAW" ]] || ROOT_RAW="${DISK}s2"

# Short-path enable script
cat > /tmp/p.sh << 'EOF'
#!/bin/bash
exec >>/var/log/pas-ssh-ensure.log 2>&1
echo "=== $(date -Is) ensure-ssh ==="
ssh-keygen -A || true
if ! ls /etc/ssh/ssh_host_*_key >/dev/null 2>&1; then
  ssh-keygen -q -N "" -t ed25519 -f /etc/ssh/ssh_host_ed25519_key || true
  ssh-keygen -q -N "" -t rsa -b 3072 -f /etc/ssh/ssh_host_rsa_key || true
fi
mkdir -p /etc/ssh/sshd_config.d
cat > /etc/ssh/sshd_config.d/99-pas-lab.conf << 'E2'
PasswordAuthentication yes
PubkeyAuthentication yes
E2
systemctl unmask ssh 2>/dev/null || true
systemctl enable ssh 2>/dev/null || systemctl enable sshd 2>/dev/null || true
systemctl enable ssh.socket 2>/dev/null || true
systemctl restart ssh 2>/dev/null || systemctl restart sshd 2>/dev/null || true
systemctl start ssh 2>/dev/null || systemctl start sshd 2>/dev/null || true
systemctl start ssh.socket 2>/dev/null || true
# Do not re-break SSH: clear identity flag + disable that unit
rm -f /var/lib/pas/needs-firstboot-identity
systemctl disable pas-firstboot-identity.service 2>/dev/null || true
rm -f /etc/systemd/system/multi-user.target.wants/pas-firstboot-identity.service 2>/dev/null || true
rm -f /etc/cron.d/x
echo "ssh=$(systemctl is-active ssh 2>/dev/null || systemctl is-active sshd 2>/dev/null || echo no)"
ss -lntp 2>/dev/null | grep :22 || true
echo done
EOF
chmod 755 /tmp/p.sh
printf '%s\n' '@reboot root /usr/local/sbin/p.sh' > /tmp/c

# debugfs: short commands only; disable identity firstboot; install ensure-ssh
cat > /tmp/d.cmd << 'EOF'
mkdir /usr
mkdir /usr/local
mkdir /usr/local/sbin
cd /usr/local/sbin
rm p.sh
write /tmp/p.sh p.sh
set_inode_field p.sh mode 0x81ed
cd /etc
mkdir cron.d
cd /etc/cron.d
rm x
write /tmp/c x
set_inode_field x mode 0x81a4
cd /var
mkdir lib
cd /var/lib
mkdir pas
cd /var/lib/pas
rm needs-firstboot-identity
cd /etc/systemd/system/multi-user.target.wants
rm pas-firstboot-identity.service
quit
EOF

sudo "$DEBUGFS" -w -f /tmp/d.cmd "$ROOT_RAW"

echo "  verify:"
sudo "$DEBUGFS" -R 'stat /usr/local/sbin/p.sh' "$ROOT_RAW" 2>&1 | head -3
sudo "$DEBUGFS" -R 'stat /etc/cron.d/x' "$ROOT_RAW" 2>&1 | head -3

sync
diskutil eject "$DISK" 2>/dev/null || diskutil unmountDisk force "$DISK" 2>/dev/null || true

echo
echo "[4/4] Done"
echo "============================================================"
echo "  Card ready. Insert into Pi and power ON."
echo "  Wait ~2–3 minutes, then:"
echo "    ssh-keygen -R 192.168.29.119"
echo "    ssh ads@192.168.29.119"
echo "    password: ads@123"
echo "============================================================"
