"""
eSpeak NG TTS backend — the fallback when Piper is unavailable or fails.

Intelligible but robotic; used only so the system never goes silent (or emits
the old synthetic warble tone). Install on the host:  apt-get install espeak-ng
"""

import os
import shutil
import subprocess

ESPEAK_BIN = os.getenv("ESPEAK_BIN", "espeak-ng")

# Map voice ids (Azure voice names from tts_service.VOICE_PROFILES) to eSpeak
# language codes. eSpeak supports Hindi ("hi") and English.
ESPEAK_LANG = {
    "hi-IN-SwaraNeural": "hi",
    "hi-IN-MadhurNeural": "hi",
    "en-IN-NeerjaNeural": "en-us",
    "en-IN-PrabhatNeural": "en-us",
    "en-US-JennyNeural": "en-us",
    "en-US-GuyNeural": "en-us",
}


def generate_espeak_tts(text: str, voice_id: str, output_path: str):
    """Render `text` to a WAV at `output_path` using eSpeak NG.

    Returns (success: bool, message: str). Output is run through ffmpeg by the
    caller, so the native format/rate here is not important.
    """
    if not shutil.which(ESPEAK_BIN):
        return False, f"eSpeak NG not found ({ESPEAK_BIN}); run apt-get install espeak-ng"

    lang = ESPEAK_LANG.get(voice_id, "en-us")
    try:
        subprocess.run(
            [ESPEAK_BIN, "-v", lang, "-w", output_path, text],
            capture_output=True,
            check=True,
            timeout=30,
        )
        if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
            return False, "eSpeak produced no output"
        return True, "eSpeak NG TTS generated (fallback)"
    except Exception as e:  # noqa: BLE001
        return False, f"eSpeak error: {e}"
