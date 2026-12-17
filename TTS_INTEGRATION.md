# TTS Integration & IVR Script Synchronization

## Overview

The TTS Management system now supports full synchronization between the Dashboard and the IVR system. Changes made in the dashboard are automatically reflected in the IVR audio prompts.

## Architecture

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│   Dashboard     │────▶│   Backend API    │────▶│   FreeSWITCH    │
│  (Next.js)      │     │   (FastAPI)      │     │    IVR          │
└─────────────────┘     └──────────────────┘     └─────────────────┘
                               │                           │
                               ▼                           ▼
                        ┌──────────────┐          ┌──────────────┐
                        │  PostgreSQL  │          │  Audio Files │
                        │ ivr_scripts  │          │  (.wav)      │
                        └──────────────┘          └──────────────┘
                               │
                               ▼
                        ┌──────────────┐
                        │    MinIO     │
                        │   (Cache)    │
                        └──────────────┘
```

## IVR Script Synchronization

### Database Schema

```sql
CREATE TABLE ivr_scripts (
    id SERIAL PRIMARY KEY,
    script_type VARCHAR(50) UNIQUE NOT NULL,  -- welcome, pin_entry, etc.
    name VARCHAR(100) NOT NULL,
    text TEXT NOT NULL,
    voice VARCHAR(50) DEFAULT 'female_hi',
    is_active BOOLEAN DEFAULT TRUE,
    audio_url VARCHAR(500),
    cache_key VARCHAR(200),
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### Default Scripts

| script_type | name | default text |
|-------------|------|--------------|
| welcome | Welcome Greeting | Welcome to the Public Announcement System. Please enter your PIN code. |
| pin_entry | PIN Entry | Please enter your 4-digit PIN followed by the hash key. |
| zone_selection | Zone Selection | Enter the zone number where you want to broadcast your message. |
| recording_prompt | Recording Prompt | Please record your message after the tone. Press hash when finished. |
| confirmation | Confirmation | Press 1 to re-record, or 2 to confirm and send. |
| goodbye | Goodbye | Thank you for using the Public Announcement System. Goodbye. |
| invalid_pin | Invalid PIN | Invalid PIN. Please try again. |
| invalid_zone | Invalid Zone | Invalid zone. Please try again. |

## API Endpoints

### IVR Management Endpoints

#### `GET /api/ivr/scripts`
List all IVR scripts from database.

**Response:**
```json
{
  "status": "success",
  "data": [
    {
      "script_type": "welcome",
      "name": "Welcome Greeting",
      "text": "Welcome to the Public Announcement System...",
      "voice": "female_hi",
      "is_active": true,
      "audio_url": "http://.../welcome.wav",
      "updated_at": "2024-03-04T18:05:43"
    }
  ]
}
```

#### `GET /api/ivr/script/{script_type}`
Get specific script (used by FreeSWITCH Lua).

**Response:**
```json
{
  "status": "success",
  "data": {
    "script_type": "welcome",
    "name": "Welcome Greeting",
    "text": "Welcome...",
    "voice": "female_hi",
    "audio_url": "http://..."
  }
}
```

#### `PUT /api/ivr/script/{script_type}`
Update script text, voice, or active status.

**Request:**
```json
{
  "name": "New Name",
  "text": "New script text...",
  "voice": "female_hi",
  "is_active": true
}
```

#### `POST /api/ivr/scripts/sync-with-tts`
Generates TTS audio for all active scripts and updates audio URLs.

**Response:**
```json
{
  "status": "success",
  "data": [
    {
      "script_type": "welcome",
      "status": "success",
      "audio_url": "http://..."
    }
  ]
}
```

### TTS Endpoints

#### `GET /api/tts/voices`
Returns available voice profiles.

#### `POST /api/tts/preview`
Generate one-time preview (not cached).

#### `POST /api/tts/generate`
Generate TTS with MinIO caching.

#### `GET /api/tts/ivr/audio/{script_type}`
Get IVR audio URL by script type (fetches from DB first, falls back to defaults).

## Dashboard Workflow

### 1. Load Scripts
```typescript
// On component mount
const response = await fetch('/api/ivr/scripts');
const scripts = response.data; // Populates the table
```

### 2. Edit Script
```typescript
// When admin saves changes
const response = await fetch('/api/ivr/script/welcome', {
  method: 'PUT',
  body: JSON.stringify({
    text: 'New welcome message...',
    voice: 'female_hi'
  })
});
```

### 3. Deploy to IVR
```typescript
// Two-step deployment process

// Step 1: Sync with TTS (generates audio)
await fetch('/api/ivr/scripts/sync-with-tts', { method: 'POST' });

// Step 2: Deploy to FreeSWITCH
await fetch('/api/tts/ivr/deploy', {
  method: 'POST',
  body: JSON.stringify({ prompts: {...} })
});
```

## IVR Audio File Mapping

| script_type (DB) | FreeSWITCH File |
|------------------|-----------------|
| welcome | welcome.wav |
| pin_entry | pin_entry.wav |
| zone_selection | zone_selection.wav |
| recording_prompt | recording_prompt.wav |
| confirmation | confirmation.wav |
| goodbye | goodbye.wav |
| invalid_pin | invalid_pin.wav |
| invalid_zone | invalid_zone.wav |

## Voice Profiles

| Profile | Voice | Language |
|---------|-------|----------|
| female_hi | hi-IN-SwaraNeural | Hindi (Primary) |
| male_hi | hi-IN-MadhurNeural | Hindi |
| female_en | en-IN-NeerjaNeural | English (Indian) |
| male_en | en-IN-PrabhatNeural | English (Indian) |
| female_en_us | en-US-JennyNeural | English (US) |
| male_en_us | en-US-GuyNeural | English (US) |

## Caching Strategy

```
First Request:
  Admin updates script text in dashboard
    ↓
  Admin clicks "Deploy to IVR"
    ↓
  POST /api/ivr/scripts/sync-with-tts
    ↓
  Azure TTS API generates audio
    ↓
  FFmpeg processes (8000Hz, mono)
    ↓
  Saves to MinIO cache
    ↓
  Updates DB with audio_url
    ↓
  Deploys to FreeSWITCH sounds directory

Second Request (Same text):
  MinIO CACHE HIT
    ↓
  Returns cached audio immediately
    ↓
  No Azure API call (₹0 cost)
```

## Environment Variables

```bash
# Azure Speech Service
AZURE_SPEECH_KEY=your_key_here
AZURE_SPEECH_REGION=centralindia

# MinIO
MINIO_ENDPOINT=minio:9000
MINIO_ACCESS_KEY=pas_admin
MINIO_SECRET_KEY=password
MINIO_BUCKET=pas-recordings

# Database (for ivr_scripts table)
DATABASE_URL=postgresql://pas_admin:password@pas-postgres:5432/pas_engine
```

## Testing the Integration

### 1. Update a Script
1. Open Dashboard: http://<host>:3000
2. Navigate to: TTS Management tab
3. Click: Edit on "Welcome Greeting"
4. Change text to: "Welcome to Patna Railway Station"
5. Click: Save Changes

### 2. Deploy to IVR
1. Click: "Deploy to IVR" tab
2. Click: "Deploy to IVR" button
3. Wait for: "All IVR prompts deployed successfully!"

### 3. Test IVR Call
1. Call 9090
2. Hear the new welcome message
3. Verify the updated text is played

### 4. Verify API
```bash
# Check script in database
curl http://<host>:8000/api/ivr/script/welcome

# Should return updated text and audio URL
```

## Troubleshooting

### Scripts not updating in IVR
1. Check if deploy completed: `curl /api/ivr/scripts`
2. Verify audio files in FreeSWITCH:
   ```bash
   docker exec pas-freeswitch ls -la /usr/share/freeswitch/sounds/custom/
   ```
3. Reload FreeSWITCH XML:
   ```bash
   docker exec pas-freeswitch fs_cli -x 'reloadxml'
   ```

### Audio not playing
1. Check if audio_url is set: `curl /api/ivr/script/{type}`
2. Test audio directly: Open audio_url in browser
3. Check FreeSWITCH logs: `docker logs pas-freeswitch`

### Dashboard not loading scripts
1. Check API health: `curl /health`
2. Verify database connection
3. Check browser console for errors
