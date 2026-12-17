# Azure TTS Integration Setup

## Overview

The PAS (Platform Announcement System) uses **Microsoft Azure Speech Service** with **hi-IN-SwaraNeural** voice - a natural-sounding Hindi female voice. All TTS audio is cached in MinIO to avoid repeated Azure API calls (saving costs).

## Architecture

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│  Dashboard  │────▶│  API Engine  │────▶│  Azure TTS  │
└─────────────┘     └──────────────┘     └─────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │   MinIO      │ ◀── Cache storage
                    │  (S3 API)    │     (pas-recordings bucket)
                    └──────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │  FreeSWITCH  │ ◀── IVR playback
                    │  IVR System  │
                    └──────────────┘
```

## Configuration

### 1. Azure Speech Key (Required for real voice)

Edit `pas-backend/.env`:

```bash
AZURE_SPEECH_KEY=your_actual_azure_key_here
AZURE_SPEECH_REGION=centralindia
```

Get your key from: https://portal.azure.com → Speech Services → Keys and Endpoint

### 2. MinIO Configuration (Already configured)

```bash
MINIO_ENDPOINT=localhost:9000
MINIO_ACCESS_KEY=pas_admin
MINIO_SECRET_KEY=super_secret_password
MINIO_BUCKET=pas-recordings
```

Access MinIO dashboard: http://<host>:9001 (pas_admin / super_secret_password)

## Available Voices

| Profile | Voice | Language | Use Case |
|---------|-------|----------|----------|
| `female_hi` | hi-IN-SwaraNeural | Hindi | Primary IVR voice |
| `male_hi` | hi-IN-MadhurNeural | Hindi | Alternative |
| `female_en` | en-IN-NeerjaNeural | Indian English | English announcements |
| `male_en` | en-IN-PrabhatNeural | Indian English | Alternative |
| `female_en_us` | en-US-JennyNeural | US English | International |
| `male_en_us` | en-US-GuyNeural | US English | Alternative |

## API Endpoints

### Generate Single TTS
```bash
curl -X POST http://localhost:8000/api/tts/generate \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Your announcement text here",
    "voice": "female_hi",
    "format": "ivr"
  }'
```

### Batch Generate IVR Prompts
```bash
curl -X POST http://localhost:8000/api/tts/ivr/generate \
  -H "Content-Type: application/json" \
  -d '{
    "prompts": {
      "welcome": {"text": "Namaskar...", "voice": "female_hi"},
      "retry_pin": {"text": "Galat PIN...", "voice": "female_hi"}
    }
  }'
```

### List Available Voices
```bash
curl http://localhost:8000/api/tts/voices
```

## IVR Prompt Files

Located in: `pas-backend/config/freeswitch/sounds/custom/`

| File | Purpose |
|------|---------|
| `welcome.wav` | Initial greeting + PIN prompt |
| `retry_pin.wav` | Invalid PIN message |
| `max_retries.wav` | Too many failed attempts |
| `ask_zone.wav` | Zone selection prompt |
| `retry_zone.wav` | Invalid zone message |
| `start_record.wav` | Recording instructions |
| `goodbye.wav` | Thank you / confirmation |

## Audio Format

All IVR audio is formatted as:
- **Sample Rate**: 8000 Hz
- **Channels**: Mono (1)
- **Codec**: PCM 16-bit
- **Format**: WAV

This ensures compatibility with FreeSWITCH telephony system.

## Caching Strategy

1. **Cache Key**: MD5 hash of `text:voice:format`
2. **Cache Location**: `pas-recordings` bucket in MinIO
3. **Cache Path**: `tts/{voice}/{format}/{hash}.wav`
4. **Cache Hit**: Returns MinIO URL immediately (zero Azure cost)
5. **Cache Miss**: Generates via Azure, stores in MinIO

### Cost Savings

- Azure F0 Free Tier: 500,000 characters/month
- With caching: Repeated announcements = ZERO cost
- Typical IVR prompt: ~100 characters
- Free tier = ~5,000 unique announcements/month

## Fallback Mode (No Azure Key)

If `AZURE_SPEECH_KEY` is not set, the system generates synthetic audio (tone patterns) for testing. This allows development without Azure credits.

## Regenerating Prompts

Use the helper script:

```bash
cd pas-backend

# Verify current files
python3 scripts/generate_ivr_prompts.py --verify-only

# Regenerate all prompts (with Azure key set)
python3 scripts/generate_ivr_prompts.py

# Custom prompts from JSON file
python3 scripts/generate_ivr_prompts.py --custom-prompts my_prompts.json
```

## Custom Prompts JSON Format

```json
{
  "welcome": {
    "text": "Your custom welcome message",
    "voice": "female_hi"
  },
  "retry_pin": {
    "text": "Your custom retry message",
    "voice": "female_hi"
  }
}
```

## Dashboard Integration

The TTS Management Panel (`TTSManagementPanel.tsx`) provides a web UI for:

1. **Generate**: Create new TTS audio
2. **Preview**: Listen to generated audio
3. **Deploy**: Push to FreeSWITCH sounds directory
4. **Cache Status**: View MinIO cache contents

Access at: http://<host>:3000 (TTS Management tab)

## Troubleshooting

### TTS Generation Fails
1. Check Azure key: `docker exec pas-api-engine env | grep AZURE`
2. Verify API health: `curl http://localhost:8000/api/health`
3. Check MinIO: `mc ls minio/pas-recordings/tts/`

### Audio Not Playing
1. Verify file format: `file config/freeswitch/sounds/custom/*.wav`
2. Check FreeSWITCH mount: `docker exec pas-freeswitch ls /usr/share/freeswitch/sounds/custom/`
3. Test dialplan: `docker exec pas-freeswitch fs_cli -x "show calls"`

### Cache Issues
1. Clear MinIO cache: `mc rm -r minio/pas-recordings/tts/`
2. Regenerate prompts: `python3 scripts/generate_ivr_prompts.py`

## Azure Pricing Reference

- **F0 (Free)**: 500K chars/month, 20 requests/minute
- **S0 (Standard)**: $1 per 1M characters

With intelligent caching, most systems never exceed the free tier.

## Security Notes

- Azure key should be kept secret (use .env file, never commit)
- MinIO credentials are internal only
- Presigned URLs expire after 1 hour (configurable)
