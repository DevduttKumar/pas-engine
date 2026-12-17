#!/usr/bin/env bash
#
# recover-ssh-from-mac.sh — headless SSH recovery via SD card on a Mac.
#
# CRITICAL: debugfs has a ~80-char command buffer. Use only SHORT paths.
# CRITICAL: run this in Terminal.app with Full Disk Access (not via osascript).
#
#   brew install e2fsprogs
#   # Pi OFF, SD inserted:
#   bash deploy/factory/recover-ssh-from-mac.sh
#
set -euo pipefail

DISK="${1:-}"

DEBUGFS=""
for c in /opt/homebrew/opt/e2fsprogs/sbin/debugfs /usr/local/opt/e2fsprogs/sbin/debugfs; do
  [[ -x "$c" ]] && DEBUGFS="$c" && break
done
[[ -n "$DEBUGFS" ]] || { echo "brew install e2fsprogs" >&2; exit 1; }

find_pi_disk() {
  diskutil list external physical 2>/dev/null | awk '
    /^\/dev\/disk[0-9]+/ { disk=$1 }
    /bootfs|Windows_FAT_32/ { if (disk != "") print disk; disk="" }
  ' | head -1
}

if [[ -z "$DISK" ]]; then
  DISK=$(find_pi_disk || true)
fi
[[ -n "$DISK" ]] || { echo "Insert Pi SD card (Pi powered OFF)." >&2; exit 1; }

DISK="/dev/$(basename "$DISK" | sed 's/^r//')"
RDISK=$(echo "$DISK" | sed 's|/disk|/rdisk|')
BOOT_PART="${DISK}s1"
ROOT_RAW="${RDISK}s2"

echo "Disk: $DISK  root: $ROOT_RAW  debugfs: $DEBUGFS"
diskutil info "$DISK" | egrep 'Disk Size|Protocol' || true

# ---------- A) boot FAT ----------
echo
echo "[A] Boot partition"
diskutil mount "$BOOT_PART" 2>/dev/null || diskutil mountDisk "$DISK" 2>/dev/null || true
sleep 1
BOOT=""
for cand in /Volumes/bootfs /Volumes/boot /Volumes/BOOT; do
  [[ -f "$cand/cmdline.txt" ]] && BOOT="$cand" && break
done
[[ -n "$BOOT" ]] || { for cand in /Volumes/*; do [[ -f "$cand/cmdline.txt" ]] && BOOT="$cand" && break; done; }
[[ -n "$BOOT" ]] || { echo "bootfs not found under /Volumes" >&2; exit 1; }

touch "$BOOT/ssh"
if [[ -f "$BOOT/cmdline.txt" ]]; then
  cp "$BOOT/cmdline.txt" "$BOOT/cmdline.txt.bak"
  line=$(tr -d '\n' < "$BOOT/cmdline.txt")
  line=$(echo "$line" | sed -E 's/ *systemd\.run[^ ]*//g; s/  +/ /g; s/[[:space:]]+$//')
  printf '%s\n' "$line" > "$BOOT/cmdline.txt"
fi
rm -f "$BOOT/pas-fix-ssh.sh" 2>/dev/null || true
sync
echo "  boot ready ($BOOT)"

# ---------- B) rootfs ----------
echo
echo "[B] Unmounting for raw write"
diskutil unmountDisk force "$DISK"
sleep 1
[[ -e "$ROOT_RAW" ]] || ROOT_RAW="${DISK}s2"

# Files with short host paths (debugfs buffer limit)
cat > /tmp/p.sh << 'EOF'
#!/bin/bash
exec >>/var/log/pas-fix-ssh.log 2>&1
echo "=== $(date -Is) ==="
mkdir -p /etc/ssh/sshd_config.d
ssh-keygen -A || true
if ! ls /etc/ssh/ssh_host_*_key >/dev/null 2>&1; then
  ssh-keygen -q -N "" -t ed25519 -f /etc/ssh/ssh_host_ed25519_key || true
  ssh-keygen -q -N "" -t rsa -b 3072 -f /etc/ssh/ssh_host_rsa_key || true
fi
chmod 600 /etc/ssh/ssh_host_*_key 2>/dev/null || true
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
rm -f /var/lib/pas/needs-firstboot-identity
# remove oneshot enable so it does not loop forever (script stays for manual re-run)
rm -f /etc/cron.d/x
echo "ssh: $(systemctl is-active ssh 2>/dev/null || systemctl is-active sshd 2>/dev/null || echo no)"
ss -lntp 2>/dev/null | grep :22 || true
echo done
EOF
chmod 755 /tmp/p.sh

# cron @reboot — short path /etc/cron.d/x (avoids long systemd wants/ symlink)
# Must end with newline; run as root
printf '%s\n' '@reboot root /tmp/p.sh' > /tmp/c
# Wait - script must live on rootfs at a path cron can run. Put script at /tmp/p.sh
# on rootfs is wiped on boot (tmpfs)! Use /usr/local/sbin/p.sh instead.
printf '%s\n' '@reboot root /usr/local/sbin/p.sh' > /tmp/c

# Unit with short name p.service — enable via cron is more reliable than long symlink
cat > /tmp/u << 'EOF'
[Unit]
Description=PAS SSH fix
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/p.sh

[Install]
WantedBy=multi-user.target
EOF

# debugfs command file — use cd so each command stays short
# Mode 0100755 = 0x81ed regular executable
# Mode 0100644 = 0x81a4 regular file
cat > /tmp/d.cmd << 'EOF'
mkdir /usr
mkdir /usr/local
mkdir /usr/local/sbin
cd /usr/local/sbin
rm p.sh
write /tmp/p.sh p.sh
set_inode_field p.sh mode 0x81ed
cd /etc
mkdir systemd
cd /etc/systemd
mkdir system
cd /etc/systemd/system
rm p.service
write /tmp/u p.service
set_inode_field p.service mode 0x81a4
cd /etc/systemd/system
mkdir multi-user.target.wants
cd /etc/systemd/system/multi-user.target.wants
rm p.service
symlink /etc/systemd/system/p.service p.service
cd /etc
mkdir cron.d
cd /etc/cron.d
rm x
write /tmp/c x
set_inode_field x mode 0x81a4
quit
EOF

echo
echo "[B] Writing to rootfs with debugfs (enter Mac password for sudo)..."
echo "    If this fails with 'Operation not permitted', enable Full Disk Access"
echo "    for Terminal, then: killall Terminal && reopen, retry."
echo

# MUST use Terminal sudo (FDA applies here). Do NOT use osascript.
if ! sudo "$DEBUGFS" -w -f /tmp/d.cmd "$ROOT_RAW"; then
  echo "debugfs write failed" >&2
  exit 1
fi

echo
echo "[C] Verify..."
sudo "$DEBUGFS" -R 'stat /usr/local/sbin/p.sh' "$ROOT_RAW" || true
sudo "$DEBUGFS" -R 'stat /etc/systemd/system/p.service' "$ROOT_RAW" || true
sudo "$DEBUGFS" -R 'stat /etc/systemd/system/multi-user.target.wants/p.service' "$ROOT_RAW" || true
sudo "$DEBUGFS" -R 'stat /etc/cron.d/x' "$ROOT_RAW" || true

OK=0
if sudo "$DEBUGFS" -R 'stat /usr/local/sbin/p.sh' "$ROOT_RAW" 2>&1 | grep -q 'Type: regular'; then
  echo "  OK /usr/local/sbin/p.sh"
  OK=1
else
  echo "  FAIL /usr/local/sbin/p.sh missing"
fi
if sudo "$DEBUGFS" -R 'stat /etc/cron.d/x' "$ROOT_RAW" 2>&1 | grep -q 'Type: regular'; then
  echo "  OK /etc/cron.d/x (@reboot)"
  OK=1
fi

if [[ "$OK" -ne 1 ]]; then
  echo
  echo "ERROR: files not on disk. Check Full Disk Access for Terminal, then:" >&2
  echo "  diskutil unmountDisk force $DISK" >&2
  echo "  sudo $DEBUGFS -w -f /tmp/d.cmd $ROOT_RAW" >&2
  exit 1
fi

# Show size of installed script (proves content written)
echo
echo "[D] Dump first lines of installed script:"
sudo "$DEBUGFS" -R 'dump /usr/local/sbin/p.sh /tmp/p-out.sh' "$ROOT_RAW" 2>/dev/null || true
if [[ -f /tmp/p-out.sh ]]; then
  head -5 /tmp/p-out.sh
  wc -c /tmp/p-out.sh
fi

sync
diskutil eject "$DISK" 2>/dev/null || diskutil unmountDisk force "$DISK" 2>/dev/null || true

echo
echo "=== SUCCESS ==="
echo "1. SD → Pi → power ON"
echo "2. Wait 3 minutes (cron @reboot + systemd start SSH)"
echo "3. ssh-keygen -R 192.168.29.119"
echo "4. ssh ads@192.168.29.119   (password: ads@123)"
echo
echo "On Pi after login, log is: /var/log/pas-fix-ssh.log"
