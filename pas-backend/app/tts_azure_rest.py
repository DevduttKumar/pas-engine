"""
Azure TTS using REST API (bypasses SDK platform issues)
"""

import os
import requests
import tempfile
import wave
import struct
import math
from typing import Tuple

AZURE_SPEECH_KEY = os.getenv("AZURE_SPEECH_KEY", "")
AZURE_SPEECH_REGION = os.getenv("AZURE_SPEECH_REGION", "centralindia")

VOICE_MAPPINGS = {
    "female_hi": "hi-IN-SwaraNeural",
    "male_hi": "hi-IN-MadhurNeural",
    "female_en": "en-IN-NeerjaNeural",
    "male_en": "en-IN-PrabhatNeural",
    "female_en_us": "en-US-JennyNeural",
    "male_en_us": "en-US-GuyNeural",
}


def generate_fallback_audio(text: str, output_path: str, sample_rate: int = 16000) -> Tuple[bool, str]:
    """Generate synthetic audio when Azure fails"""
    try:
        duration = min(2 + len(text) * 0.08, 10)  # Slightly faster
        num_samples = int(sample_rate * duration)
        
        with wave.open(output_path, 'w') as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            
            for i in range(num_samples):
                t = i / sample_rate
                
                # Smoother, less "scrubby" sound with gentler modulation
                # Base frequency with slower vibrato (2Hz instead of 3Hz)
                freq1 = 280 + 20 * math.sin(2 * math.pi * 2 * t)
                freq2 = freq1 * 1.5  # Perfect fifth instead of octave
                
                # Combine waves with different weighting
                sample = (0.6 * math.sin(2 * math.pi * freq1 * t) +
                         0.3 * math.sin(2 * math.pi * freq2 * t))
                
                # Smoother envelope (3Hz instead of 4Hz, squared for smoother transitions)
                envelope = 0.3 + 0.7 * (0.5 + 0.5 * math.sin(2 * math.pi * 3 * t)) ** 2
                sample *= envelope
                
                # Scale to 16-bit range with slight attenuation to prevent clipping
                sample_int = int(sample * 28000)
                sample_int = max(-32768, min(32767, sample_int))
                wav_file.writeframes(struct.pack('<h', sample_int))
        
        return True, "Fallback audio generated"
    except Exception as e:
        return False, f"Fallback error: {e}"


def generate_azure_tts_rest(
    text: str,
    voice_id: str,
    output_path: str,
    format_type: str = "ivr"
) -> Tuple[bool, str]:
    """
    Generate TTS using Azure REST API
    Falls back to synthetic audio if Azure fails
    """
    # Map format types to sample rates for fallback audio
    sample_rate_mapping = {
        "ivr": 8000,
        "pa_speakers": 44100,
        "web": 22050
    }
    target_sample_rate = sample_rate_mapping.get(format_type, 8000)
    
    if not AZURE_SPEECH_KEY:
        print(f"[TTS] No Azure key, using fallback for: {text[:30]}...")
        return generate_fallback_audio(text, output_path, sample_rate=target_sample_rate)
    
    # Map format types
    format_mapping = {
        "ivr": "riff-16khz-16bit-mono-pcm",
        "pa_speakers": "riff-44khz-16bit-mono-pcm",
        "web": "audio-16khz-32kbitrate-mono-mp3"
    }
    output_format = format_mapping.get(format_type, "riff-16khz-16bit-mono-pcm")
    
    # Build SSML
    ssml = f"""<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>
        <voice name='{voice_id}'>
            <prosody rate='medium' pitch='default'>{text}</prosody>
        </voice>
    </speak>"""
    
    # Azure TTS REST endpoint
    url = f"https://{AZURE_SPEECH_REGION}.tts.speech.microsoft.com/cognitiveservices/v1"
    
    headers = {
        "Ocp-Apim-Subscription-Key": AZURE_SPEECH_KEY,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": output_format,
        "User-Agent": "PAS-Engine"
    }
    
    try:
        response = requests.post(url, headers=headers, data=ssml.encode('utf-8'), timeout=30)
        
        if response.status_code == 200:
            # Save audio
            with open(output_path, 'wb') as f:
                f.write(response.content)
            print(f"[TTS] Azure REST success: {voice_id} -> {text[:30]}...")
            return True, "Azure TTS generated successfully"
        else:
            print(f"[TTS] Azure REST failed: {response.status_code}, using fallback")
            return generate_fallback_audio(text, output_path, sample_rate=target_sample_rate)
            
    except Exception as e:
        print(f"[TTS] Azure REST error: {e}, using fallback")
        return generate_fallback_audio(text, output_path, sample_rate=target_sample_rate)


if __name__ == "__main__":
    # Test
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        path = f.name
    
    success, msg = generate_azure_tts_rest(
        "Welcome to the Public Announcement System",
        "hi-IN-SwaraNeural",
        path
    )
    print(f"Result: {success}, {msg}")
    print(f"Output: {path}")
