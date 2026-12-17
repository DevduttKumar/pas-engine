#!/usr/bin/env bash
#
# shrink-image.sh — shrink a full-disk golden .img so it fits other 32GB cards.
#
# Problem:
#   capture-image.sh / dd copies the ENTIRE card (e.g. 29.7 GiB). Another vendor's
#   "32GB" card may only expose ~29.0 GiB → flash fails. Empty free space is still
#   in the image.
#
# Fix:
#   PiShrink (or equivalent) shrinks the root ext4 + partition table to "used size"
#   only (typically ~12–18 GiB for PAS), then first boot expands to fill the new card.
#
# Run on Linux (recommended) or a Linux VM — NOT on the Pi that is still using the card.
# macOS cannot resize ext4 natively; use a Ubuntu VM / spare Linux box / cloud instance.
#
# Usage:
#   # From an uncompressed image:
#   sudo bash deploy/factory/shrink-image.sh ~/releases/pas-engine-pi5-v1.3.0.img
#
#   # From compressed (needs free space for full .img temporarily):
#   sudo bash deploy/factory/shrink-image.sh ~/releases/pas-engine-pi5-v1.3.0.img.xz
#
# Output:
#   <same-dir>/pas-engine-pi5-v1.3.0-shrunk.img
#   <same-dir>/pas-engine-pi5-v1.3.0-shrunk.img.xz   (if xz available)
#
# Then flash the -shrunk.img.xz with Raspberry Pi Imager → Use custom.
#
set -euo pipefail

SRC="${1:-}"
if [[ -z "$SRC" || ! -f "$SRC" ]]; then
  echo "Usage: sudo bash shrink-image.sh <image.img|image.img.xz>" >&2
  exit 1
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root (needs loop mounts / resize2fs)" >&2
  exit 1
fi

# PiShrink only runs properly on Linux
if [[ "$(uname -s)" != "Linux" ]]; then
  echo "ERROR: shrink-image.sh must run on Linux (got $(uname -s))." >&2
  echo "On Mac: copy the .img.xz to a Linux VM/PC, run this script, copy -shrunk.img.xz back." >&2
  echo "See deploy/factory/README.md § Shrinking images." >&2
  exit 1
fi

command -v xz >/dev/null || { echo "xz required" >&2; exit 1; }
command -v resize2fs >/dev/null || { echo "install e2fsprogs" >&2; exit 1; }
command -v parted >/dev/null || { echo "install parted" >&2; exit 1; }

WORKDIR="${WORKDIR:-$(dirname "$(readlink -f "$SRC")")}"
BASENAME=$(basename "$SRC")
STEM="${BASENAME%.xz}"
STEM="${STEM%.img}"
RAW="$WORKDIR/${STEM}.img"
OUT_IMG="$WORKDIR/${STEM}-shrunk.img"
OUT_XZ="$WORKDIR/${STEM}-shrunk.img.xz"
PISHRINK="${PISHRINK:-/usr/local/bin/pishrink.sh}"

echo "=== PAS golden image shrink ==="
echo "  SRC: $SRC"
echo "  OUT: $OUT_IMG (+ .xz)"
echo

# --- ensure uncompressed .img ---
if [[ "$SRC" == *.xz ]]; then
  if [[ ! -f "$RAW" ]]; then
    echo "[1/4] Decompressing xz → $RAW (needs free space ≈ full card size)..."
    xz -dkv -T0 "$SRC" || xz -dkv "$SRC"
    # xz -dk writes STEM.img next to .xz
    if [[ ! -f "$RAW" ]]; then
      # sometimes name is file.img.xz → file.img
      RAW="${SRC%.xz}"
    fi
  else
    echo "[1/4] Using existing $RAW"
  fi
else
  RAW="$SRC"
  echo "[1/4] Using $RAW"
fi

[[ -f "$RAW" ]] || { echo "Missing uncompressed image: $RAW" >&2; exit 1; }
ls -lh "$RAW"

# --- install PiShrink if missing ---
echo "[2/4] Ensuring PiShrink..."
if [[ ! -x "$PISHRINK" ]]; then
  curl -fsSL -o /tmp/pishrink.sh \
    https://raw.githubusercontent.com/Drewsif/PiShrink/master/pishrink.sh
  install -m 755 /tmp/pishrink.sh /usr/local/bin/pishrink.sh
  PISHRINK=/usr/local/bin/pishrink.sh
fi

# --- shrink (auto-expand on first boot is default; good for smaller 32GB cards) ---
echo "[3/4] Running PiShrink (this takes several minutes)..."
# -a : aggressive (optional); default expands root on first boot of flashed card
# Copy first so we keep the full original if wanted
cp -f "$RAW" "$OUT_IMG"
"$PISHRINK" "$OUT_IMG"

ls -lh "$OUT_IMG"
BEFORE=$(stat -c%s "$RAW" 2>/dev/null || stat -f%z "$RAW")
AFTER=$(stat -c%s "$OUT_IMG" 2>/dev/null || stat -f%z "$OUT_IMG")
echo "  size before: $BEFORE bytes"
echo "  size after:  $AFTER bytes"

# --- compress ---
echo "[4/4] Compressing xz..."
xz -T0 -9 -f -k "$OUT_IMG"
ls -lh "$OUT_XZ"

echo
echo "=== Done ==="
echo "Flash this file (fits other 32GB cards):"
echo "  $OUT_XZ"
echo
echo "Raspberry Pi Imager → Use custom → select the -shrunk.img.xz"
echo "First boot will expand the root partition to fill the target card."
echo
echo "Optional cleanup (free tens of GB):"
echo "  rm -f \"$RAW\"   # only if you still have the .xz original"
