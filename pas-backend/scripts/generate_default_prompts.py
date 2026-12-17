#!/usr/bin/env python3
"""
Generate default IVR prompts using Azure TTS (Swara Neural Voice)
This script generates all standard IVR audio files with Hindi voice
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from app.tts_service import generate_voice

# Default IVR prompts in Hindi
DEFAULT_PROMPTS = {
    "welcome.wav": {
        "text": "रेलवे अनाउंसमेंट सिस्टम में आपका स्वागत है। कृपया अपना चार अंकों का पिन कोड दर्ज करें।",
        "voice": "female_hi",
        "description": "Welcome message at call start"
    },
    "retry_pin.wav": {
        "text": "गलत पिन। कृपया फिर से कोशिश करें।",
        "voice": "female_hi",
        "description": "Invalid PIN warning"
    },
    "max_retries.wav": {
        "text": "अधिकतम प्रयास पार हो गए हैं। धन्यवाद।",
        "voice": "female_hi",
        "description": "Max attempts exceeded"
    },
    "ask_zone.wav": {
        "text": "प्रमाणीकरण सफल। कृपया जोन नंबर दर्ज करें।",
        "voice": "female_hi",
        "description": "Prompt for zone selection"
    },
    "retry_zone.wav": {
        "text": "गलत जोन। कृपया सही जोन नंबर दर्ज करें।",
        "voice": "female_hi",
        "description": "Invalid zone warning"
    },
    "start_record.wav": {
        "text": "कृपया बीप के बाद अपना संदेश रिकॉर्ड करें। समाप्त करने के लिए हैश दबाएं।",
        "voice": "female_hi",
        "description": "Recording instructions"
    },
    "goodbye.wav": {
        "text": "धन्यवाद। आपका संदेश सफलतापूर्वक रिकॉर्ड कर लिया गया है।",
        "voice": "female_hi",
        "description": "Thank you message"
    }
}

# English versions (alternative)
ENGLISH_PROMPTS = {
    "welcome.wav": {
        "text": "Welcome to the Railway Announcement System. Please enter your 4 digit PIN code.",
        "voice": "female_en",
    },
    "retry_pin.wav": {
        "text": "Invalid PIN. Please try again.",
        "voice": "female_en",
    },
    "max_retries.wav": {
        "text": "Maximum attempts exceeded. Thank you.",
        "voice": "female_en",
    },
    "ask_zone.wav": {
        "text": "Authentication successful. Please enter zone number.",
        "voice": "female_en",
    },
    "retry_zone.wav": {
        "text": "Invalid zone. Please enter a valid zone number.",
        "voice": "female_en",
    },
    "start_record.wav": {
        "text": "Please record your announcement after the beep. Press hash when finished.",
        "voice": "female_en",
    },
    "goodbye.wav": {
        "text": "Thank you. Your announcement has been recorded successfully.",
        "voice": "female_en",
    }
}


def generate_all_prompts(language="hindi"):
    """Generate all IVR prompts for the specified language"""
    prompts = DEFAULT_PROMPTS if language == "hindi" else ENGLISH_PROMPTS
    
    print(f"🎵 Generating {language} IVR prompts using Azure TTS...\n")
    
    results = {}
    for filename, config in prompts.items():
        print(f"📝 Generating: {filename}")
        print(f"   Text: {config['text'][:50]}...")
        
        result = generate_voice(
            text=config["text"],
            voice_profile=config["voice"],
            format_type="ivr",
            use_cache=True
        )
        
        results[filename] = result
        
        if result["status"] == "success":
            print(f"   ✅ Success - Cache: {'HIT' if result['cache_hit'] else 'MISS'}")
        else:
            print(f"   ❌ Failed: {result['message']}")
        print()
    
    # Summary
    success_count = sum(1 for r in results.values() if r["status"] == "success")
    cache_hits = sum(1 for r in results.values() if r.get("cache_hit"))
    
    print("=" * 50)
    print(f"📊 Generation Summary:")
    print(f"   Total: {len(prompts)}")
    print(f"   Success: {success_count}")
    print(f"   Cache Hits: {cache_hits} (saved Azure quota)")
    print(f"   Cache Misses: {len(prompts) - cache_hits}")
    print("=" * 50)
    
    if success_count == len(prompts):
        print("\n✅ All prompts generated successfully!")
        print("\n🔗 Access URLs:")
        for filename, result in results.items():
            if result["status"] == "success":
                print(f"   {filename}: {result['url'][:80]}...")
    
    return results


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Generate IVR prompts")
    parser.add_argument(
        "--language",
        choices=["hindi", "english"],
        default="hindi",
        help="Language for prompts (default: hindi)"
    )
    
    args = parser.parse_args()
    
    # Check if Azure key is configured
    azure_key = os.getenv("AZURE_SPEECH_KEY", "")
    if not azure_key or azure_key == "your_azure_speech_key_here":
        print("⚠️  WARNING: AZURE_SPEECH_KEY not configured!")
        print("   Set it in .env file or environment variable.")
        print("   Get your free key from: https://portal.azure.com")
        print()
        print("   Continuing with placeholder check...")
        print()
    
    results = generate_all_prompts(args.language)
    
    # Exit with error code if any failed
    failed = sum(1 for r in results.values() if r["status"] != "success")
    sys.exit(0 if failed == 0 else 1)
