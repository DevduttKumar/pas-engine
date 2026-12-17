#!/usr/bin/env bash
#
# capture-image.sh — create a flashable .img from an SD card or block device.
# Run on the **imaging PC** (Linux or macOS), NOT on the Pi.
#
# Prerequisites:
#   - Golden Pi prepared with prepare-golden.sh and powered off
#   - Card reader with the golden card inserted
#
# Linux example:
#   sudo bash deploy/factory/capture-image.sh /dev/sdX ~/releases/pas-engine-pi5-v1.1.0.img
#
# macOS example (find disk with diskutil list — use the whole disk rdisk for speed):
#   diskutil list
#   sudo bash deploy/factory/capture-image.sh /dev/rdisk4 ~/releases/pas-engine-pi5-v1.1.0.img
#
# Then SHRINK (required before shipping — other 32GB cards are often smaller):
#   sudo bash deploy/factory/shrink-image.sh ~/releases/pas-engine-pi5-v1.3.0.img
# That produces *-shrunk.img.xz. Do NOT only xz the full-card .img for distribution.
#
# Flash with Raspberry Pi Imager → "Use custom" → the *-shrunk.img.xz
#
set -euo pipefail

SRC="${1:-}"
DST="${2:-}"

if [[ -z "$SRC" || -z "$DST" ]]; then
  echo "Usage: sudo bash capture-image.sh <block-device> <output.img>" >&2
  echo "  Linux: /dev/sdX   macOS: /dev/rdiskN" >&2
  exit 1
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root (needs raw disk access)" >&2
  exit 1
fi

if [[ ! -b "$SRC" && ! -e "$SRC" ]]; then
  echo "Source device not found: $SRC" >&2
  exit 1
fi

mkdir -p "$(dirname "$DST")"

echo "About to image:"
echo "  FROM: $SRC"
echo "  TO:   $DST"
echo
echo "ALL DATA ON THE DESTINATION FILE will be overwritten."
echo "Make sure $SRC is the golden SD card, not your system disk."
read -r -p "Type YES to continue: " conf
[[ "$conf" == "YES" ]] || { echo "Aborted"; exit 1; }

# Unmount any auto-mounted partitions (macOS)
if command -v diskutil >/dev/null 2>&1; then
  diskutil unmountDisk "$SRC" 2>/dev/null || true
fi
if command -v umount >/dev/null 2>&1; then
  umount "${SRC}"* 2>/dev/null || true
fi

echo "Reading (this can take 10–40 minutes depending on card size)..."
if command -v pv >/dev/null 2>&1; then
  pv "$SRC" > "$DST"
else
  dd if="$SRC" of="$DST" bs=4m status=progress conv=fsync
fi

sync

# This script runs under sudo, so the image lands owned by root. That breaks the very next
# step: PiShrink runs in a Linux VM and reads the image over a Multipass mount, which maps
# the host user (not root) into the guest. A root-owned file shows up inside the VM as
# `nobody`, unreadable by ubuntu AND by root, and PiShrink dies with "Permission denied".
# Hand it back to whoever invoked sudo.
if [[ -n "${SUDO_USER:-}" ]]; then
    chown "$SUDO_USER" "$DST" 2>/dev/null || true
fi

ls -lh "$DST"
echo
echo "Done. NEXT (required for other 32GB cards):"
echo "  sudo bash deploy/factory/shrink-image.sh \"$DST\""
echo "  # ship the resulting *-shrunk.img.xz — not the full-card .img alone"
echo "Flash with Raspberry Pi Imager → Use custom → *-shrunk.img.xz"
echo
echo "NOTE: shrink IN PLACE if disk is tight — passing a second filename makes PiShrink"
echo "      copy the full image first, which needs another ~30 GB free."
