#!/bin/bash
# Download Piper voice models used by the PAS Engine TTS backend.
#
# Voices (from https://github.com/rhasspy/piper/blob/master/VOICES.md):
#   - hi_IN-priyamvada-medium  (female Hindi ≈ Swara stand-in)
#   - hi_IN-pratham-medium     (male Hindi)
#   - en_US-lessac-medium      (female English — clearer default for IVR)
#   - en_US-amy-medium         (female English, lighter fallback)
#   - en_US-ryan-high          (male English)
#
# Each voice is an .onnx model + a .onnx.json config; both are required.
# Models are NOT committed to git (tens of MB each) — run this once on the host.
#
# Usage:
#   bash scripts/download_piper_voices.sh [TARGET_DIR]
# Defaults TARGET_DIR to $PIPER_MODEL_DIR or ./models/piper.

set -e

TARGET_DIR="${1:-${PIPER_MODEL_DIR:-$(cd "$(dirname "$0")/.." && pwd)/models/piper}}"
BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main"

# voice path on HF  ->  filename stem
VOICES=(
  "hi/hi_IN/priyamvada/medium|hi_IN-priyamvada-medium"
  "hi/hi_IN/pratham/medium|hi_IN-pratham-medium"
  "en/en_US/lessac/medium|en_US-lessac-medium"
  "en/en_US/amy/medium|en_US-amy-medium"
  "en/en_US/ryan/high|en_US-ryan-high"
)

mkdir -p "$TARGET_DIR"
echo "Downloading Piper voices into: $TARGET_DIR"

for entry in "${VOICES[@]}"; do
  path="${entry%%|*}"
  stem="${entry##*|}"
  for ext in onnx onnx.json; do
    url="$BASE/$path/$stem.$ext?download=true"
    out="$TARGET_DIR/$stem.$ext"
    # Re-fetch empty/corrupt files (0-byte "exists" breaks Piper JSON load).
    if [ -f "$out" ] && [ -s "$out" ]; then
      echo "  exists: $stem.$ext ($(wc -c <"$out") bytes)"
    else
      echo "  fetch:  $stem.$ext"
      rm -f "$out"
      curl -fL --retry 5 --retry-delay 2 -o "$out" "$url"
      if [ ! -s "$out" ]; then
        echo "ERROR: empty download for $stem.$ext" >&2
        exit 1
      fi
    fi
  done
  # onnx models should be multi-MB; json configs a few KB
  onnx_sz=$(wc -c <"$TARGET_DIR/$stem.onnx")
  if [ "$onnx_sz" -lt 1000000 ]; then
    echo "ERROR: $stem.onnx too small ($onnx_sz bytes) — delete and re-run" >&2
    exit 1
  fi
done

echo "Done. Set PIPER_MODEL_DIR=$TARGET_DIR in .env (or it matches the default)."
echo "Verify Piper works:"
echo "  echo 'system check' | piper --model $TARGET_DIR/en_US-lessac-medium.onnx --output_file /tmp/piper_test.wav && echo OK"
