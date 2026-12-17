#!/usr/bin/env python3
"""
Render the IVR prompt WAVs the dialplan (pas_ivr.xml) plays.

Prompt text + voice are read from the ivr_scripts DB table — the same rows the
TTS Studio edits — so the dashboard and this CLI share a single source of truth
and can't drift. If the DB is unreachable or has no live prompts, a built-in
fallback set is used so a fresh box can still bootstrap its audio.

Generated audio is intentionally NOT committed to git, so run this once per
deployment (and whenever you change prompt text/voice). It uses the configured
TTS engine (Piper by default) via the same pipeline as the API, writing 8 kHz
mono PCM WAVs (FreeSWITCH "ivr" format) into the sounds/custom dir that
docker-compose mounts into FreeSWITCH at /usr/share/freeswitch/sounds/custom.

The script_type of each row is used as the filename and MUST match the paths
referenced in pas_ivr.xml (see IVR_PROMPT_TYPES below). Note: deploying prompts
from the TTS Studio does the same thing for one or all scripts at once, so this
CLI is mainly for first-time setup / headless regeneration.

Usage (from pas-backend/, with the venv active):
    python3 scripts/generate_ivr_prompts.py
Optional env:
    IVR_PROMPT_VOICE   voice for fallback prompts / DB rows missing a voice
                       (default female_en; female_hi for Hindi — use Devanagari)
    IVR_SOUNDS_DIR     output dir (default config/freeswitch/sounds/custom)
"""

import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BACKEND, ".env"))

# This CLI runs on the host, next to the DB's published port. The container
# service name "postgres" from .env won't resolve here (start_api.sh strips
# DB_* from .env for the host API for the same reason), so fall back to loopback.
if os.environ.get("DB_HOST") == "postgres":
    os.environ["DB_HOST"] = "127.0.0.1"

from app.tts_service import generate_voice, get_local_path  # noqa: E402

DEFAULT_VOICE = os.getenv("IVR_PROMPT_VOICE", "female_en")
SOUNDS_DIR = os.getenv(
    "IVR_SOUNDS_DIR", os.path.join(BACKEND, "config", "freeswitch", "sounds", "custom")
)

# The prompt files the dialplan (pas_ivr.xml) plays; script_type == filename.
# Keep in sync with IVR_PROMPT_TYPES in app/tts_routes.py.
IVR_PROMPT_TYPES = {
    "welcome", "zone_selection", "action_menu", "recording_prompt",
    "confirmation", "invalid_pin", "invalid_zone", "goodbye",
    "broadcast_start", "max_retries", "invalid_choice",
}

# Built-in fallback, used only when the DB can't be read or has no live prompts.
# Mirrors migration 004's canonical text.
FALLBACK_PROMPTS = {
    "welcome": "Welcome to the Public Announcement System. Please enter your four digit PIN.",
    "zone_selection": "Please enter the zone number you wish to address.",
    "action_menu": "To record an announcement, press one. For a live broadcast, press two.",
    "recording_prompt": "Please record your announcement after the beep. Press the hash key when you are finished.",
    "confirmation": "To confirm and broadcast your announcement, press 1. To record again, press 2.",
    "invalid_pin": "The PIN you entered is invalid. Please try again.",
    "invalid_zone": "The zone number you entered is invalid. Please try again.",
    # Played right before the call is hung up, in both the recorded and live
    # broadcast flows (pas_confirm.lua / pas_live_broadcast.lua).
    "goodbye": "Thank you for using Public Address System.",
    "broadcast_start": "You are now live. Please make your announcement.",
    "max_retries": "Maximum attempts exceeded. Goodbye.",
    "invalid_choice": "Invalid choice. Please try again.",
}


def load_prompts_from_db():
    """Return {script_type: (text, voice)} for active live IVR prompts in the
    ivr_scripts table, or None if the DB can't be read or has none."""
    try:
        from app.db import get_db_connection

        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT script_type, text, voice FROM ivr_scripts WHERE is_active = true"
        )
        rows = cur.fetchall()
        cur.close()
        conn.close()
    except Exception as e:  # noqa: BLE001 - any DB issue falls back to defaults
        print(f"[DB] Could not read ivr_scripts ({e}); using built-in fallback")
        return None

    prompts = {
        r["script_type"]: (r["text"], r["voice"] or DEFAULT_VOICE)
        for r in rows
        if r["script_type"] in IVR_PROMPT_TYPES
    }
    return prompts or None


def main() -> int:
    os.makedirs(SOUNDS_DIR, exist_ok=True)

    db_prompts = load_prompts_from_db()
    if db_prompts:
        source = "ivr_scripts DB"
        prompts = db_prompts
    else:
        source = "built-in fallback"
        prompts = {name: (text, DEFAULT_VOICE) for name, text in FALLBACK_PROMPTS.items()}

    missing = IVR_PROMPT_TYPES - set(prompts)
    if missing:
        print(f"[WARN] no active prompt for: {', '.join(sorted(missing))} "
              "(its .wav will not be regenerated)")

    print(f"Engine={os.getenv('TTS_ENGINE', 'piper')} source={source} -> {SOUNDS_DIR}")
    failures = 0
    for name, (text, voice) in sorted(prompts.items()):
        result = generate_voice(text, voice_profile=voice, format_type="ivr", use_cache=False)
        if result.get("status") != "success" or not result.get("cache_key"):
            print(f"  x {name}: {result.get('message')}")
            failures += 1
            continue
        src = get_local_path(result["cache_key"])
        dst = os.path.join(SOUNDS_DIR, f"{name}.wav")
        shutil.copyfile(src, dst)
        print(f"  ok {name}.wav  ({os.path.getsize(dst)} bytes)  [{voice}]")
    if failures:
        print(f"Done with {failures} failure(s).")
        return 1
    print("All prompts generated. Files appear live in FreeSWITCH via the bind mount.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
