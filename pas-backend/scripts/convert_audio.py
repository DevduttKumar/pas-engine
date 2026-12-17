#!/usr/bin/env python3
"""
Audio Conversion Utility for FreeSWITCH IVR
Converts any audio file to FreeSWITCH compatible format:
- Sample Rate: 8000 Hz
- Format: 16-bit PCM
- Channels: Mono (1 channel)
"""

import os
import sys
import subprocess
from pathlib import Path

# FreeSWITCH compatible audio specs
FS_SAMPLE_RATE = 8000
FS_CHANNELS = 1
FS_CODEC = "pcm_s16le"

# IVR sound files mapping
IVR_FILES = {
    "welcome.wav": "Welcome message - played at call start",
    "retry_pin.wav": "Invalid PIN warning",
    "max_retries.wav": "Max attempts exceeded - disconnect",
    "ask_zone.wav": "Prompt for zone selection",
    "retry_zone.wav": "Invalid zone warning", 
    "start_record.wav": "Recording instructions",
    "goodbye.wav": "Thank you message - call end"
}

# Defaults to the repo's sounds dir (relative to this script); override with PAS_SOUNDS_DIR.
SOUNDS_DIR = Path(
    os.getenv(
        "PAS_SOUNDS_DIR",
        Path(__file__).resolve().parent.parent / "config/freeswitch/sounds/custom",
    )
)


def convert_to_freeswitch_format(input_file, output_file=None):
    """
    Convert any audio file to FreeSWITCH compatible WAV format
    
    Args:
        input_file: Path to input audio file
        output_file: Path to output file (optional)
    
    Returns:
        bool: True if conversion successful
    """
    input_path = Path(input_file)
    
    if not input_path.exists():
        print(f"❌ Error: Input file not found: {input_file}")
        return False
    
    if output_file is None:
        # If no output specified, convert in place (keep same name)
        output_path = input_path
        # Create temp file for conversion
        temp_output = input_path.parent / f"temp_{input_path.name}"
    else:
        output_path = Path(output_file)
        temp_output = output_path
    
    # Ensure output directory exists
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    # FFmpeg command for FreeSWITCH compatibility
    cmd = [
        "ffmpeg",
        "-y",  # Overwrite output file
        "-i", str(input_path),  # Input file
        "-ar", str(FS_SAMPLE_RATE),  # Sample rate: 8000 Hz
        "-ac", str(FS_CHANNELS),  # Channels: 1 (mono)
        "-acodec", FS_CODEC,  # Codec: PCM 16-bit little-endian
        "-f", "wav",  # Format: WAV
        str(temp_output)
    ]
    
    try:
        print(f"🎵 Converting: {input_path.name}")
        print(f"   Output: {output_path}")
        print(f"   Specs: {FS_SAMPLE_RATE}Hz, {FS_CHANNELS}ch, 16-bit PCM")
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=True
        )
        
        # If converting in place, replace original
        if output_file is None and temp_output != input_path:
            os.replace(temp_output, input_path)
        
        print(f"✅ Conversion successful: {output_path.name}")
        return True
        
    except subprocess.CalledProcessError as e:
        print(f"❌ Conversion failed: {e}")
        print(f"   Error: {e.stderr}")
        # Clean up temp file if exists
        if temp_output.exists() and temp_output != input_path:
            temp_output.unlink()
        return False
    except FileNotFoundError:
        print("❌ Error: ffmpeg not found. Please install ffmpeg.")
        return False


def convert_all_ivr_files():
    """Convert all IVR audio files in the sounds directory"""
    print("🔄 Converting all IVR audio files to FreeSWITCH format...\n")
    
    converted = 0
    failed = 0
    
    for filename in IVR_FILES.keys():
        file_path = SOUNDS_DIR / filename
        
        if file_path.exists():
            if convert_to_freeswitch_format(file_path):
                converted += 1
            else:
                failed += 1
        else:
            print(f"⚠️  Missing: {filename} - {IVR_FILES[filename]}")
            failed += 1
    
    print(f"\n📊 Conversion Summary:")
    print(f"   ✅ Successful: {converted}")
    print(f"   ❌ Failed: {failed}")
    print(f"   📁 Location: {SOUNDS_DIR}")
    
    return failed == 0


def check_file_compatibility(filepath):
    """Check if a WAV file is FreeSWITCH compatible"""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=sample_rate,channels,bits_per_raw_sample",
        "-of", "default=noprint_wrappers=1",
        str(filepath)
    ]
    
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        output = result.stdout.strip()
        
        # Parse output
        info = {}
        for line in output.split('\n'):
            if '=' in line:
                key, value = line.split('=', 1)
                info[key] = value
        
        sample_rate = int(info.get('sample_rate', 0))
        channels = int(info.get('channels', 0))
        bits = int(info.get('bits_per_raw_sample', 0)) if info.get('bits_per_raw_sample') else 16
        
        is_compatible = (
            sample_rate == FS_SAMPLE_RATE and
            channels == FS_CHANNELS and
            bits == 16
        )
        
        status = "✅ Compatible" if is_compatible else "❌ Needs conversion"
        print(f"{status}: {Path(filepath).name}")
        print(f"   Sample Rate: {sample_rate}Hz (need {FS_SAMPLE_RATE}Hz)")
        print(f"   Channels: {channels} (need {FS_CHANNELS})")
        print(f"   Bit Depth: {bits}-bit (need 16-bit)")
        
        return is_compatible
        
    except Exception as e:
        print(f"❌ Error checking {filepath}: {e}")
        return False


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Convert audio files to FreeSWITCH compatible format"
    )
    parser.add_argument(
        "input",
        nargs="?",
        help="Input audio file to convert"
    )
    parser.add_argument(
        "-o", "--output",
        help="Output file path (optional, defaults to same name)"
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Convert all IVR files in sounds directory"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check compatibility of files without converting"
    )
    
    args = parser.parse_args()
    
    if args.all:
        success = convert_all_ivr_files()
        sys.exit(0 if success else 1)
    
    elif args.check:
        print("🔍 Checking FreeSWITCH compatibility...\n")
        for filename in IVR_FILES.keys():
            file_path = SOUNDS_DIR / filename
            if file_path.exists():
                check_file_compatibility(file_path)
                print()
            else:
                print(f"❌ Missing: {filename}\n")
    
    elif args.input:
        success = convert_to_freeswitch_format(args.input, args.output)
        sys.exit(0 if success else 1)
    
    else:
        parser.print_help()
        print("\n📋 IVR Files needed:")
        for filename, description in IVR_FILES.items():
            print(f"   • {filename}: {description}")


if __name__ == "__main__":
    main()
