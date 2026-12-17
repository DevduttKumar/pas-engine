"""
Piper TTS backend (local, offline neural TTS).

Piper is invoked as a short-lived CLI per synthesis (like ffmpeg) — it loads the
model, renders one WAV, and exits, so there is NO persistent process and no
steady-state RAM cost. IVR prompts are generated once and cached, so Piper is
not involved during calls at all.

Install on the host (inside the venv):  pip install piper-tts
Download voices with:                   scripts/download_piper_voices.sh
"""

import os
import shutil
import subprocess

# `piper` console script (from `pip install piper-tts`). Override if needed,
# e.g. PIPER_BIN="python3 -m piper".
PIPER_BIN = os.getenv("PIPER_BIN", "piper")

# Directory holding the *.onnx (+ *.onnx.json) voice models.
PIPER_MODEL_DIR = os.getenv(
    "PIPER_MODEL_DIR", "/home/ads/pas-engine/pas-backend/models/piper"
)

# Map the voice ids generate_voice() passes (Azure voice names, from
# tts_service.VOICE_PROFILES) to Piper model filenames.
#
# Azure "Swara" (hi-IN-SwaraNeural) ≈ hi_IN-priyamvada-medium (Hindi female).
# Do NOT use a Hindi model for English IVR text — Piper then mangles English
# (stutter / wrong words). English profiles must use English .onnx models.
# Override any entry via env, e.g. PIPER_MODEL_en_IN_NeerjaNeural=...
PIPER_VOICE_MODELS = {
    "hi-IN-SwaraNeural": "hi_IN-priyamvada-medium.onnx",   # female Hindi ≈ Swara
    "hi-IN-MadhurNeural": "hi_IN-pratham-medium.onnx",     # male Hindi
    # English female: lessac is clearer/less "toy" than amy for IVR English.
    # Override: PIPER_MODEL_en_IN_NeerjaNeural=en_US-amy-medium.onnx
    "en-IN-NeerjaNeural": os.getenv(
        "PIPER_MODEL_en_IN_NeerjaNeural", "en_US-lessac-medium.onnx"
    ),
    "en-IN-PrabhatNeural": "en_US-ryan-high.onnx",
    "en-US-JennyNeural": os.getenv(
        "PIPER_MODEL_en_US_JennyNeural", "en_US-lessac-medium.onnx"
    ),
    "en-US-GuyNeural": "en_US-ryan-high.onnx",
}

# Fallback when a voice id isn't mapped.
PIPER_DEFAULT_MODEL = os.getenv("PIPER_DEFAULT_MODEL", "en_US-lessac-medium.onnx")

# Speaking rate (Piper --length-scale): higher = slower / more deliberate.
# English defaults slower so Indian listeners can follow IVR prompts clearly.
# Override: PIPER_LENGTH_SCALE=1.0  PIPER_LENGTH_SCALE_EN=1.25
def _is_english_voice(voice_id: str) -> bool:
    v = (voice_id or "").replace("_", "-").lower()
    return v.startswith("en-")


def length_scale_for(voice_id: str) -> float:
    """Phoneme length scale for this voice (higher = slower)."""
    if _is_english_voice(voice_id):
        return float(os.getenv("PIPER_LENGTH_SCALE_EN", "1.25"))
    return float(os.getenv("PIPER_LENGTH_SCALE", "1.05"))


def sentence_silence_for(voice_id: str) -> float:
    """Seconds of silence after each sentence (helps IVR clarity)."""
    if _is_english_voice(voice_id):
        return float(os.getenv("PIPER_SENTENCE_SILENCE_EN", "0.35"))
    return float(os.getenv("PIPER_SENTENCE_SILENCE", "0.2"))


def render_params_tag(voice_id: str) -> str:
    """Stable tag for cache keys so speed changes bust old WAV cache entries."""
    return f"ls{length_scale_for(voice_id):.2f}_ss{sentence_silence_for(voice_id):.2f}"


def _model_path(voice_id: str) -> str:
    """Resolve the absolute .onnx path for a voice id (env override wins)."""
    override = os.getenv("PIPER_MODEL_" + voice_id.replace("-", "_"))
    filename = override or PIPER_VOICE_MODELS.get(voice_id, PIPER_DEFAULT_MODEL)
    return os.path.join(PIPER_MODEL_DIR, filename)


def generate_piper_tts(text: str, voice_id: str, output_path: str):
    """Render `text` to a WAV at `output_path` using Piper.

    Returns (success: bool, message: str). The caller (tts_service) runs the
    result through process_with_ffmpeg to reach the target format, so the WAV's
    native sample rate here doesn't matter.
    """
    if not shutil.which(PIPER_BIN.split()[0]):
        return False, f"Piper binary not found ({PIPER_BIN}); run pip install piper-tts"

    model = _model_path(voice_id)
    if not os.path.exists(model):
        return False, f"Piper model missing for {voice_id}: {model}"

    ls = length_scale_for(voice_id)
    ss = sentence_silence_for(voice_id)
    cmd = PIPER_BIN.split() + [
        "--model", model,
        "--output_file", output_path,
        "--length-scale", str(ls),
        "--sentence-silence", str(ss),
    ]
    try:
        subprocess.run(
            cmd,
            input=text.encode("utf-8"),
            capture_output=True,
            check=True,
            timeout=90,
        )
        if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
            return False, "Piper produced no output"
        return True, (
            f"Piper TTS generated ({os.path.basename(model)}, "
            f"length_scale={ls}, sentence_silence={ss})"
        )
    except subprocess.CalledProcessError as e:
        return False, f"Piper error: {e.stderr.decode(errors='ignore') if e.stderr else e}"
    except Exception as e:  # noqa: BLE001 - surface any failure to the fallback
        return False, f"Piper error: {e}"
