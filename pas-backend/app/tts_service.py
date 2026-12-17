"""
Azure TTS Service with Local Caching
Integrates Microsoft Azure Speech Service (Swara Neural Voice)
with intelligent local caching for zero-cost operation.
"""

import os
import hashlib
import tempfile
import shutil
from pathlib import Path
from typing import Optional, Tuple

# Azure Configuration
AZURE_SPEECH_KEY = os.getenv("AZURE_SPEECH_KEY", "")
AZURE_SPEECH_REGION = os.getenv("AZURE_SPEECH_REGION", "centralindia")

# Import REST-based Azure TTS (bypasses SDK platform issues)
from .tts_azure_rest import generate_azure_tts_rest, VOICE_MAPPINGS as REST_VOICE_MAPPINGS

# Local Storage Configuration
RECORDINGS_DIR = os.getenv("RECORDINGS_DIR", "/shared/recordings")

# Voice Mappings
VOICE_PROFILES = {
    # Hindi Voices (Swara Neural)
    "female_hi": "hi-IN-SwaraNeural",  # Primary Swara voice
    "male_hi": "hi-IN-MadhurNeural",
    
    # English Voices
    "female_en": "en-IN-NeerjaNeural",
    "male_en": "en-IN-PrabhatNeural",
    
    # Alternative English
    "female_en_us": "en-US-JennyNeural",
    "male_en_us": "en-US-GuyNeural",
}

# Audio Format Configurations
AUDIO_FORMATS = {
    "ivr": {
        "sample_rate": 8000,
        "channels": 1,
        "codec": "pcm_s16le",
        "description": "FreeSWITCH IVR compatible"
    },
    "pa_speakers": {
        "sample_rate": 44100,
        "channels": 2,
        "codec": "pcm_s16le",
        "description": "High quality PA speakers"
    },
    "web": {
        "sample_rate": 22050,
        "channels": 1,
        # PCM (not libmp3lame): process_with_ffmpeg muxes into a `-f wav`
        # container, and the cache file is served as audio/wav with a .wav name.
        # MP3 data inside a WAV container fails to decode in browsers (garbled
        # "scrubbing" playback), so keep web as plain PCM WAV.
        "codec": "pcm_s16le",
        "description": "Web browser compatible (PCM WAV)"
    }
}


def ensure_bucket_exists() -> None:
    """Ensure the local recordings directory exists"""
    try:
        os.makedirs(RECORDINGS_DIR, exist_ok=True)
    except Exception as e:
        print(f"[Storage Error] {e}")


def generate_cache_key(text: str, voice: str, format_type: str = "ivr") -> str:
    """
    Generate a unique cache key based on text, voice, format, and render params.
    Include Piper length-scale / silence so slowing English speech does not
    keep serving older faster cached WAVs.
    """
    render_tag = ""
    try:
        from .tts_piper import render_params_tag
        render_tag = render_params_tag(voice)
    except Exception:  # noqa: BLE001 - cache key must never fail generation
        render_tag = ""
    content = f"{text}:{voice}:{format_type}:{render_tag}"
    hash_key = hashlib.md5(content.encode()).hexdigest()[:16]
    return f"tts/{voice}/{format_type}/{hash_key}.wav"


def get_local_path(cache_key: str) -> str:
    """Get the absolute path for a cache key"""
    return os.path.join(RECORDINGS_DIR, cache_key)


def check_cache(cache_key: str) -> Optional[str]:
    """
    Check if audio file exists in local cache
    Returns the object name if found, None otherwise
    """
    local_path = get_local_path(cache_key)
    if os.path.exists(local_path):
        print(f"[CACHE HIT] {cache_key}")
        return cache_key
    
    print(f"[CACHE MISS] {cache_key}")
    return None


def upload_to_cache(local_source_path: str, cache_key: str) -> bool:
    """Move generated audio to local cache directory"""
    try:
        dest_path = get_local_path(cache_key)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        shutil.copy2(local_source_path, dest_path)
        print(f"[CACHE SAVE] {cache_key}")
        return True
    except Exception as e:
        print(f"[UPLOAD ERROR] {e}")
        return False


def get_presigned_url(cache_key: str, expires: int = 3600) -> str:
    """URL the dashboard uses to play this audio — RELATIVE, on purpose.

    It must NOT be absolute. The old version hardcoded http://localhost:8000, so when the
    dashboard was opened from anywhere but the Pi itself, the browser's <audio src> pointed
    at the OPERATOR's localhost and the clip never played — exactly the "generated audio
    fails to play" fault from the field.

    A relative path lets the browser resolve it against the host it is already talking to.
    The frontend (lib/api.ts getApiUrl / resolveAudioUrl) turns it into
    http://<the-pi-you-browsed>:8000/api/tts/audio/... , which is correct from any machine.
    """
    return f"/api/tts/audio/{cache_key}"


def generate_fallback_tts(
    text: str,
    output_path: str,
    format_type: str = "ivr"
) -> Tuple[bool, str]:
    """
    Generate a placeholder WAV file when Azure is not configured.
    Creates a simple tone pattern that represents speech for testing.
    """
    import wave
    import struct
    import math
    
    try:
        fmt = AUDIO_FORMATS.get(format_type, AUDIO_FORMATS["ivr"])
        sample_rate = fmt["sample_rate"]
        channels = fmt["channels"]
        
        # Generate ~2 seconds of audio (varies by text length)
        duration = min(2 + len(text) * 0.1, 10)  # Max 10 seconds
        num_samples = int(sample_rate * duration)
        
        # Create WAV file
        with wave.open(output_path, 'w') as wav_file:
            wav_file.setnchannels(channels)
            wav_file.setsampwidth(2)  # 16-bit
            wav_file.setframerate(sample_rate)
            
            # Generate a pattern of tones that simulates speech
            for i in range(num_samples):
                # Create a complex tone that varies
                t = i / sample_rate
                # Multiple frequencies for "voice-like" sound
                freq1 = 220 + 30 * math.sin(2 * math.pi * 3 * t)  # Base frequency with vibrato
                freq2 = freq1 * 2  # Harmonic
                
                # Combine waves
                sample = (0.5 * math.sin(2 * math.pi * freq1 * t) +
                         0.25 * math.sin(2 * math.pi * freq2 * t))
                
                # Add envelope to simulate syllables
                envelope = 0.5 + 0.5 * math.sin(2 * math.pi * 4 * t)
                sample *= envelope
                
                # Scale to 16-bit range
                sample_int = int(sample * 32767)
                sample_int = max(-32768, min(32767, sample_int))
                
                # Write to all channels
                for _ in range(channels):
                    wav_file.writeframes(struct.pack('<h', sample_int))
        
        return True, f"Fallback TTS generated (Azure key not set)"
    except Exception as e:
        return False, f"Fallback TTS Error: {str(e)}"


def generate_azure_tts(
    text: str,
    voice_id: str,
    output_path: str,
    format_type: str = "ivr"
) -> Tuple[bool, str]:
    """
    Synthesize speech with the engine selected by TTS_ENGINE.

    (Name kept for backward compatibility; generate_voice() calls this.)
      - TTS_ENGINE=piper (default): local Piper, falling back to eSpeak NG.
        Fully offline, no API key, no steady-state RAM (CLI per render).
      - TTS_ENGINE=azure: Azure Speech REST (cloud neural / Swara), with its
        own synthetic fallback if the key is missing/invalid.

    Returns (success, message). Output is a WAV that generate_voice() then runs
    through process_with_ffmpeg() for the target format.
    """
    engine = os.getenv("TTS_ENGINE", "piper").strip().lower()

    if engine == "azure":
        # Use REST API which works in containers (unlike SDK)
        return generate_azure_tts_rest(text, voice_id, output_path, format_type)

    # Local-first: Piper primary, eSpeak NG fallback (never the warble tone).
    from .tts_piper import generate_piper_tts
    ok, msg = generate_piper_tts(text, voice_id, output_path)
    if ok:
        return ok, msg

    print(f"[TTS] Piper unavailable ({msg}); falling back to eSpeak NG")
    from .tts_espeak import generate_espeak_tts
    return generate_espeak_tts(text, voice_id, output_path)


def process_with_ffmpeg(
    input_path: str,
    output_path: str,
    format_type: str = "ivr"
) -> bool:
    """
    Process audio with FFmpeg for specific use case
    format_type: 'ivr' | 'pa_speakers' | 'web'
    
    Uses high-quality resampling to prevent audio corruption
    """
    import subprocess
    
    fmt = AUDIO_FORMATS.get(format_type, AUDIO_FORMATS["ivr"])
    
    # Use high-quality resampling (soxr) and proper audio filtering
    # to prevent the "stuck disc" corruption sound
    cmd = [
        "ffmpeg",
        "-y",
        "-i", input_path,
        "-af", "aresample=resampler=soxr:precision=28:cutoff=0.91",  # High-quality resampling
        "-ar", str(fmt["sample_rate"]),
        "-ac", str(fmt["channels"]),
        "-acodec", fmt["codec"],
        "-f", "wav",
        "-map_metadata", "-1",  # Strip metadata for cleaner output
        output_path
    ]
    
    try:
        result = subprocess.run(cmd, capture_output=True, check=True, timeout=30)
        return True
    except subprocess.CalledProcessError as e:
        print(f"[FFmpeg Error] {e}")
        print(f"[FFmpeg stderr] {e.stderr.decode() if e.stderr else 'N/A'}")
        return False
    except FileNotFoundError:
        print("[FFmpeg Error] ffmpeg not found")
        return False


def generate_voice(
    text: str,
    voice_profile: str = "female_hi",
    format_type: str = "ivr",
    use_cache: bool = True
) -> dict:
    """
    Main function to generate voice with caching
    
    Args:
        text: Text to convert to speech
        voice_profile: Key from VOICE_PROFILES
        format_type: 'ivr', 'pa_speakers', or 'web'
        use_cache: Whether to reuse previously generated audio from the on-disk cache
    
    Returns:
        dict with status, url, cache_info, etc.
    """
    result = {
        "status": "error",
        "message": "",
        "url": "",
        "cache_hit": False,
        "cached_at": None,
        "format": format_type,
        "voice": voice_profile
    }
    
    # Validate voice profile
    voice_id = VOICE_PROFILES.get(voice_profile)
    if not voice_id:
        result["message"] = f"Invalid voice profile: {voice_profile}"
        return result
    
    # Initialize Local Storage
    ensure_bucket_exists()
    
    # Generate cache key
    cache_key = generate_cache_key(text, voice_id, format_type)
    
    # Check cache
    if use_cache:
        cached = check_cache(cache_key)
        if cached:
            result["status"] = "success"
            result["message"] = "Served from cache"
            result["url"] = get_presigned_url(cache_key)
            result["cache_hit"] = True
            result["cache_key"] = cache_key
            return result
    
    # Generate new TTS
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_azure:
        tmp_azure_path = tmp_azure.name
    
    try:
        # Step 1: Generate Azure TTS (with fallback)
        success, message = generate_azure_tts(text, voice_id, tmp_azure_path, format_type)
        if not success:
            result["message"] = message
            return result
        
        # Step 2: Process with FFmpeg for target format
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_final:
            tmp_final_path = tmp_final.name
        
        if not process_with_ffmpeg(tmp_azure_path, tmp_final_path, format_type):
            result["message"] = "FFmpeg processing failed"
            os.unlink(tmp_azure_path)
            os.unlink(tmp_final_path)
            return result
        
        # Step 3: Upload to Local cache
        if upload_to_cache(tmp_final_path, cache_key):
            result["status"] = "success"
            result["message"] = "Generated and cached"
            result["url"] = get_presigned_url(cache_key)
            result["cache_key"] = cache_key
            result["cached_at"] = "now"
        else:
            result["message"] = "Generated but cache save failed"
            result["url"] = f"file://{tmp_final_path}"
        
        # Cleanup temp files
        os.unlink(tmp_azure_path)
        if os.path.exists(tmp_final_path):
            os.unlink(tmp_final_path)
        
    except Exception as e:
        result["message"] = f"Error: {str(e)}"
        if os.path.exists(tmp_azure_path):
            os.unlink(tmp_azure_path)
    
    return result


def get_voice_list() -> dict:
    """Return available voice profiles"""
    return {
        "profiles": VOICE_PROFILES,
        "formats": AUDIO_FORMATS
    }


def generate_ivr_prompts(prompts_config: dict) -> dict:
    """
    Batch generate IVR prompts
    prompts_config: {
        "welcome": {"text": "Welcome...", "voice": "female_hi"},
        "retry_pin": {"text": "Invalid PIN...", "voice": "female_hi"},
        ...
    }
    """
    results = {}
    
    for prompt_name, config in prompts_config.items():
        text = config.get("text", "")
        voice = config.get("voice", "female_hi")
        
        result = generate_voice(
            text=text,
            voice_profile=voice,
            format_type="ivr",
            use_cache=True
        )
        
        results[prompt_name] = result
    
    return results
