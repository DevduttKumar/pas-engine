"""
TTS API Routes for Azure Speech Service with Caching
"""

import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional
from .tts_service import generate_voice, get_voice_list, generate_ivr_prompts

router = APIRouter(prefix="/api/tts", tags=["Text-to-Speech"])

# Prompt filenames the dialplan (pas_ivr.xml) actually plays. The Studio's
# "Deploy to IVR" can only change a live call's audio for these script types;
# anything else (emergency / after_hours / …) is still generated and previewable
# but is not part of the current call flow, so we don't write it to the IVR.
IVR_PROMPT_TYPES = {
    "welcome", "zone_selection", "action_menu", "recording_prompt",
    "confirmation", "invalid_pin", "invalid_zone", "goodbye",
    "broadcast_start", "max_retries", "invalid_choice",
}

# Host dir that docker-compose bind-mounts into FreeSWITCH at
# /usr/share/freeswitch/sounds/custom. Same default the CLI
# scripts/generate_ivr_prompts.py uses; override with IVR_SOUNDS_DIR.
_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IVR_SOUNDS_DIR = os.getenv(
    "IVR_SOUNDS_DIR",
    os.path.join(_BACKEND_DIR, "config", "freeswitch", "sounds", "custom"),
)


class TTSGenerateRequest(BaseModel):
    text: str
    voice: str = "female_hi"  # Default to Swara Neural
    format: str = "ivr"  # ivr, pa_speakers, web
    use_cache: bool = True


class TTSPreviewRequest(BaseModel):
    text: str
    voice: str = "female_hi"


class IVRPromptsRequest(BaseModel):
    prompts: dict  # {"welcome": {"text": "...", "voice": "female_hi"}}


class GenerateForScriptRequest(BaseModel):
    script_type: str
    text: str
    voice: str = "female_hi"
    format: str = "ivr"


@router.post("/generate-for-script")
async def generate_for_script(request: GenerateForScriptRequest):
    """
    Regenerate a SINGLE IVR script and, if it's a live prompt, deploy just that
    one: render fresh audio (use_cache=False so a stale entry can't sneak in),
    update the DB audio_url (the browser ▶ Play source), and overwrite
    <script_type>.wav in the FreeSWITCH sounds dir so the change takes effect on
    the next call — no full "Deploy to IVR" needed. Non-dialplan script types
    still generate/update the DB but aren't written to the live IVR.
    """
    import shutil
    import psycopg2
    from pathlib import Path
    from psycopg2.extras import RealDictCursor
    from .config import DB_CONFIG
    from .tts_service import get_local_path

    # Generate fresh TTS audio (force-regenerate; this is a "Generate" action).
    result = generate_voice(
        text=request.text,
        voice_profile=request.voice,
        format_type=request.format,
        use_cache=False,
    )

    if result["status"] != "success":
        raise HTTPException(status_code=500, detail=result["message"])

    # Update database with new audio_url
    try:
        conn = psycopg2.connect(**DB_CONFIG, cursor_factory=RealDictCursor)
        cur = conn.cursor()

        cur.execute(
            """
            UPDATE ivr_scripts
            SET audio_url = %s, updated_at = NOW()
            WHERE script_type = %s
            RETURNING script_type
            """,
            (result["url"], request.script_type)
        )

        updated = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()

        if not updated:
            print(f"[TTS] Warning: Script {request.script_type} not found in database")
        else:
            print(f"[TTS] Updated audio_url for {request.script_type}: {result['url']}")

    except Exception as e:
        print(f"[TTS] Error updating database: {e}")
        # Don't fail the request if DB update fails, audio is still generated

    # Deploy this one prompt to the live IVR if the dialplan plays it.
    deployed_to_ivr = False
    if request.script_type in IVR_PROMPT_TYPES and result.get("cache_key"):
        try:
            sounds_dir = Path(IVR_SOUNDS_DIR)
            sounds_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(
                get_local_path(result["cache_key"]),
                str(sounds_dir / f"{request.script_type}.wav"),
            )
            deployed_to_ivr = True
            print(f"[TTS] Deployed {request.script_type}.wav to live IVR")
        except Exception as e:  # noqa: BLE001 - report but don't fail generation
            print(f"[TTS] Failed to deploy {request.script_type} to IVR: {e}")

    return {
        "status": "success",
        "data": {
            "url": result["url"],
            "cache_hit": result["cache_hit"],
            "format": result["format"],
            "voice": result["voice"],
            "script_type": request.script_type,
            "deployed_to_ivr": deployed_to_ivr,
            "message": (
                "Generated and deployed to the live IVR"
                if deployed_to_ivr
                else "Generated (not a live IVR prompt — not deployed)"
            ),
        }
    }


@router.post("/generate")
async def generate_tts(request: TTSGenerateRequest):
    """
    Generate TTS audio, cached on local disk
    
    Returns cached URL if text+voice combination exists
    Otherwise generates new audio and caches it
    """
    if not request.text or len(request.text.strip()) == 0:
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    
    if len(request.text) > 5000:
        raise HTTPException(status_code=400, detail="Text too long (max 5000 chars)")
    
    result = generate_voice(
        text=request.text,
        voice_profile=request.voice,
        format_type=request.format,
        use_cache=request.use_cache
    )
    
    if result["status"] == "error":
        raise HTTPException(status_code=500, detail=result["message"])
    
    return {
        "status": "success",
        "data": {
            "url": result["url"],
            "cache_hit": result["cache_hit"],
            "format": result["format"],
            "voice": result["voice"],
            "message": result["message"]
        }
    }


@router.post("/preview")
async def preview_tts(request: TTSPreviewRequest):
    """
    Generate TTS preview (always generates fresh, short expiry)
    """
    if not request.text or len(request.text.strip()) == 0:
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    
    # Generate without caching for preview
    result = generate_voice(
        text=request.text,
        voice_profile=request.voice,
        format_type="web",  # Use web format for preview
        use_cache=False  # Don't cache previews
    )
    
    if result["status"] == "error":
        raise HTTPException(status_code=500, detail=result["message"])
    
    return {
        "status": "success",
        "data": {
            "preview_url": result["url"],
            "voice": result["voice"],
            "expires_in": 300  # 5 minutes
        }
    }


@router.post("/ivr/generate")
async def generate_ivr_prompts_endpoint(request: IVRPromptsRequest):
    """
    Batch generate IVR prompts
    Used by dashboard to generate all IVR audio files
    """
    if not request.prompts:
        raise HTTPException(status_code=400, detail="No prompts provided")
    
    results = generate_ivr_prompts(request.prompts)
    
    # Check if all succeeded
    all_success = all(r["status"] == "success" for r in results.values())
    
    return {
        "status": "success" if all_success else "partial",
        "data": results
    }


@router.get("/voices")
async def list_voices():
    """Get available voice profiles and formats"""
    return {
        "status": "success",
        "data": get_voice_list()
    }


@router.get("/status")
async def tts_status():
    """
    Report TTS engine health. Default engine is on-device Piper (offline neural,
    no API key); eSpeak NG is the automatic fallback if the Piper binary or its
    models are missing. Azure is only used when TTS_ENGINE=azure.
    """
    import os
    import shutil
    from .tts_piper import PIPER_BIN, PIPER_MODEL_DIR, PIPER_DEFAULT_MODEL

    engine = os.getenv("TTS_ENGINE", "piper").strip().lower()

    piper_binary_found = shutil.which(PIPER_BIN.split()[0]) is not None
    models_present = False
    if os.path.isdir(PIPER_MODEL_DIR):
        models_present = any(
            f.endswith(".onnx") for f in os.listdir(PIPER_MODEL_DIR)
        )
    piper_ready = piper_binary_found and models_present

    if engine == "azure":
        mode = "azure"
    else:
        mode = "piper" if piper_ready else "espeak-fallback"

    return {
        "status": "success",
        "data": {
            "engine": engine,
            "mode": mode,
            "piper_available": piper_ready,
            "piper_binary_found": piper_binary_found,
            "piper_model_dir": PIPER_MODEL_DIR,
            "piper_default_model": PIPER_DEFAULT_MODEL,
            "piper_models_present": models_present,
            "fallback_available": True,  # eSpeak NG
            "voices": {
                "female_en": "Amy (English Female)",
                "male_en": "Ryan (English Male)",
                "female_hi": "Priyamvada (Hindi Female)",
                "male_hi": "Pratham (Hindi Male)",
            },
        },
    }


@router.get("/audio/{cache_key:path}")
async def serve_audio(cache_key: str):
    """
    Proxy audio files from local storage through the API
    This allows browsers to access audio without CORS or DNS issues
    """
    from fastapi.responses import FileResponse
    from .tts_service import get_local_path
    
    try:
        local_path = get_local_path(cache_key)
        
        if not os.path.exists(local_path):
            raise HTTPException(status_code=404, detail="Audio file not found")
        
        # Determine content type from file extension
        if cache_key.endswith('.mp3'):
            content_type = "audio/mpeg"
        else:
            content_type = "audio/wav"
        
        filename = cache_key.split('/')[-1]
        
        return FileResponse(
            path=local_path,
            media_type=content_type,
            filename=filename,
            headers={
                "Cache-Control": "no-cache, must-revalidate",  # Prevent browser caching issues
                "Pragma": "no-cache",
                "Expires": "0",
                "Accept-Ranges": "bytes"
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error serving audio: {str(e)}")


@router.get("/ivr/audio/{script_type}")
async def get_ivr_audio_by_type(script_type: str, voice: str = "female_hi"):
    """
    Get IVR audio URL by script type (welcome, pin_entry, zone_selection, etc.)
    Fetches from database first, then falls back to defaults
    """
    from .tts_service import VOICE_PROFILES, generate_voice
    import psycopg2
    from psycopg2.extras import RealDictCursor
    from .config import DB_CONFIG
    
    # Default IVR prompts mapping (fallback)
    default_prompts = {
        "welcome": "Welcome to the Public Announcement System. Please enter your PIN code.",
        "pin_entry": "Please enter your 4-digit PIN followed by the hash key.",
        "zone_selection": "Enter the zone number where you want to broadcast your message.",
        "recording_prompt": "Please record your message after the tone. Press hash when finished.",
        # Must match pas_confirm.lua: 1 = confirm/broadcast, 2 = re-record.
        "confirmation": "To confirm and broadcast your announcement, press 1. To record again, press 2.",
        "goodbye": "Thank you for using the Public Announcement System. Goodbye.",
        "invalid_pin": "Invalid PIN. Please try again.",
        "invalid_zone": "Invalid zone. Please try again.",
        "emergency": "Emergency alert. Please evacuate the building immediately.",
        "after_hours": "The system is currently in after-hours mode.",
        "maintenance": "The system is under maintenance. Please try again later.",
        "custom": "Custom message."
    }
    
    # Try to fetch from database first
    text = None
    db_voice = voice
    db_audio_url = None
    
    try:
        conn = psycopg2.connect(**DB_CONFIG, cursor_factory=RealDictCursor)
        cur = conn.cursor()
        cur.execute(
            "SELECT text, voice, audio_url FROM ivr_scripts WHERE script_type = %s AND is_active = true",
            (script_type.lower(),)
        )
        row = cur.fetchone()
        if row:
            text = row["text"]
            db_voice = row["voice"] or voice
            db_audio_url = row["audio_url"]
        cur.close()
        conn.close()
    except Exception as e:
        print(f"[TTS] Database fetch error: {e}, using defaults")
    
    # Fallback to defaults if not in database
    if not text:
        text = default_prompts.get(script_type.lower())
        if not text:
            raise HTTPException(status_code=404, detail=f"Unknown script type: {script_type}")
    
    # Map voice to Azure voice ID
    voice_id = VOICE_PROFILES.get(db_voice, "hi-IN-SwaraNeural")
    
    # If database has audio_url, verify file exists before returning
    if db_audio_url:
        from .tts_service import generate_voice
        
        # Extract cache_key from audio_url (e.g., .../api/tts/audio/{cache_key})
        cache_key = None
        try:
            if '/api/tts/audio/' in db_audio_url:
                cache_key = db_audio_url.split('/api/tts/audio/')[-1]
        except:
            pass
        
        # Verify the file exists locally
        file_exists = False
        if cache_key:
            from .tts_service import check_cache
            if check_cache(cache_key):
                file_exists = True
        
        if file_exists:
            return {
                "status": "success",
                "data": {
                    "script_type": script_type,
                    "voice": db_voice,
                    "voice_name": voice_id,
                    "audio_url": db_audio_url,
                    "cache_hit": True,
                    "text": text
                }
            }
        else:
            # File doesn't exist, need to regenerate
            print(f"[TTS] Cached file missing for {script_type}, regenerating...")
    
    # Generate or get cached audio
    result = generate_voice(
        text=text,
        voice_profile=db_voice,
        format_type="ivr",
        use_cache=True
    )
    
    if result["status"] != "success":
        raise HTTPException(status_code=500, detail=result["message"])
    
    return {
        "status": "success",
        "data": {
            "script_type": script_type,
            "voice": db_voice,
            "voice_name": voice_id,
            "audio_url": result["url"],
            "cache_hit": result.get("cache_hit", False),
            "text": text
        }
    }


@router.post("/deploy")
async def deploy_audio(request: dict):
    """
    Deploy generated audio to FreeSWITCH sounds directory
    Copies from local cache to /shared/recordings/ or FreeSWITCH sounds dir
    """
    import shutil
    from pathlib import Path
    import urllib.request
    
    source_url = request.get("source_url")
    target_filename = request.get("target_filename")
    
    if not source_url or not target_filename:
        raise HTTPException(status_code=400, detail="source_url and target_filename required")
    
    # Target directory for FreeSWITCH sounds
    sounds_dir = Path("/shared/recordings")
    sounds_dir.mkdir(parents=True, exist_ok=True)
    
    target_path = sounds_dir / target_filename
    
    try:
        # If it's a URL, download it
        if source_url.startswith("http"):
            urllib.request.urlretrieve(source_url, str(target_path))
        else:
            # Copy from local path
            shutil.copy(source_url, str(target_path))
        
        return {
            "status": "success",
            "message": f"Deployed to {target_filename}",
            "data": {
                "filename": target_filename,
                "path": str(target_path)
            }
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Deploy failed: {str(e)}")


@router.post("/ivr/deploy")
async def deploy_ivr_prompts(request: IVRPromptsRequest):
    """
    Generate IVR prompts with the configured TTS engine (Piper by default) and
    deploy them to the LIVE IVR: each known prompt is rendered as an 8 kHz mono
    WAV and written into the FreeSWITCH sounds/custom dir as <script_type>.wav —
    the exact files pas_ivr.xml plays — so edits made in the Studio take effect
    on the next call. This is the dashboard equivalent of running the CLI
    scripts/generate_ivr_prompts.py.

    Audio is regenerated fresh (use_cache=False) so a stale cache entry from an
    earlier engine (e.g. an eSpeak fallback) can never be deployed. Unknown
    script types (not in IVR_PROMPT_TYPES) are skipped — they aren't part of the
    dialplan, so writing them would do nothing.
    """
    import shutil
    from pathlib import Path
    from .tts_service import get_local_path

    sounds_dir = Path(IVR_SOUNDS_DIR)
    sounds_dir.mkdir(parents=True, exist_ok=True)

    deployed = {}
    for script_type, cfg in (request.prompts or {}).items():
        if script_type not in IVR_PROMPT_TYPES:
            deployed[script_type] = {
                "deployed": False,
                "skipped": True,
                "reason": "not a live IVR prompt (dialplan plays a fixed set)",
            }
            continue

        cfg = cfg or {}
        result = generate_voice(
            text=cfg.get("text", ""),
            voice_profile=cfg.get("voice", "female_en"),
            format_type="ivr",
            use_cache=False,
        )
        if result["status"] != "success" or not result.get("cache_key"):
            deployed[script_type] = {
                "deployed": False,
                "error": result.get("message", "generation failed"),
            }
            continue

        try:
            dst = sounds_dir / f"{script_type}.wav"
            shutil.copyfile(get_local_path(result["cache_key"]), str(dst))
            deployed[script_type] = {
                "deployed": True,
                "file": dst.name,
                "url": result.get("url"),
            }
        except Exception as e:  # noqa: BLE001 - report copy failures to the UI
            deployed[script_type] = {"deployed": False, "error": str(e)}

    deployed_count = sum(1 for v in deployed.values() if v.get("deployed"))
    skipped_count = sum(1 for v in deployed.values() if v.get("skipped"))
    failed = [k for k, v in deployed.items()
              if not v.get("deployed") and not v.get("skipped")]

    return {
        "status": "success" if not failed else "partial",
        "message": (
            f"Deployed {deployed_count} IVR prompt(s) to {sounds_dir}"
            + (f", skipped {skipped_count} non-IVR" if skipped_count else "")
            + (f", {len(failed)} failed" if failed else "")
        ),
        "data": deployed,
    }
