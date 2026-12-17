"""
IVR Routes for managing IVR scripts and serving them to FreeSWITCH
"""
from fastapi import APIRouter, HTTPException, Form
from pydantic import BaseModel
from typing import Optional, List
from .db import get_db_connection

router = APIRouter(prefix="/api/ivr", tags=["IVR"])


def _mask_pin(pin) -> str:
    """Officer PIN, safe for logs: never the value, only the digit count.

    Anything printed here lands in the pas-api PM2 log, which collect-diagnostics.sh
    ships in the support bundle. Logs are retained for 90 days, so a PIN printed once
    is a PIN readable for months.
    """
    p = str(pin or "")
    return f"{'*' * len(p)} ({len(p)} digits)" if p else "(none)"


class IVRScriptUpdate(BaseModel):
    name: Optional[str] = None
    text: Optional[str] = None
    voice: Optional[str] = None
    is_active: Optional[bool] = None


class RecordingCompleteRequest(BaseModel):
    uuid: str
    pin: str
    zone: str
    status: str = "completed"

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.gstreamer_broadcaster import GstreamerBroadcaster

class BroadcastRequest(BaseModel):
    caller_id: str
    zone_number: str
    audio_file: str

@router.post("/trigger-broadcast")
def trigger_broadcast(req: BroadcastRequest):
    """
    Triggers a GStreamer RTP broadcast to a specific zone.
    Fetches zone configuration (IP, Port, Volume) from the DB.
    """
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM zones WHERE zone_number = %s AND is_active = TRUE", (req.zone_number,))
        zone = cur.fetchone()
        cur.close()
        conn.close()

        if not zone:
            raise HTTPException(status_code=404, detail="Zone not found or inactive")

        ip_address = zone.get('ip_address', '127.0.0.1')
        rtp_port = zone.get('rtp_port', 5004)
        control_port = zone.get('control_port', 8080)
        volume = zone.get('default_volume', 75)

        broadcaster = GstreamerBroadcaster()
        
        # Audio file path logic depending on whether it's an absolute path from FS or just a filename
        # Assume FS sends full absolute path for recording
        success = broadcaster.broadcast(
            audio_file=req.audio_file,
            zone_number=req.zone_number,
            caller_id=req.caller_id,
            ip_address=ip_address,
            rtp_port=rtp_port,
            control_port=control_port,
            volume=volume
        )

        if success:
            return {"status": "success", "message": "Broadcast initiated"}
        else:
            raise HTTPException(status_code=500, detail="Failed to initiate broadcast")

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))



@router.get("/script/{script_type}")
async def get_script(script_type: str):
    """
    Get IVR script by type (for FreeSWITCH Lua scripts)
    
    Returns the script text and audio URL for a given script type.
    Used by the IVR dialplan to fetch dynamic scripts.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute(
            """
            SELECT script_type, name, text, voice, is_active, audio_url, updated_at
            FROM ivr_scripts 
            WHERE script_type = %s AND is_active = true
            """,
            (script_type,)
        )
        
        row = cur.fetchone()
        
        if not row:
            raise HTTPException(status_code=404, detail=f"Script not found: {script_type}")
        
        return {
            "status": "success",
            "data": {
                "script_type": row["script_type"],
                "name": row["name"],
                "text": row["text"],
                "voice": row["voice"],
                "is_active": row["is_active"],
                "audio_url": row["audio_url"],
                "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None
            }
        }
    finally:
        cur.close()
        conn.close()


@router.get("/scripts")
async def list_scripts():
    """
    List all IVR scripts
    """
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute(
            """
            SELECT script_type, name, text, voice, is_active, audio_url, updated_at
            FROM ivr_scripts
            ORDER BY id
            """
        )
        
        rows = cur.fetchall()
        
        scripts = []
        for row in rows:
            scripts.append({
                "script_type": row["script_type"],
                "name": row["name"],
                "text": row["text"],
                "voice": row["voice"],
                "is_active": row["is_active"],
                "audio_url": row["audio_url"],
                "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None
            })
        
        return {
            "status": "success",
            "data": scripts
        }
    finally:
        cur.close()
        conn.close()


@router.put("/script/{script_type}")
async def update_script(script_type: str, update: IVRScriptUpdate):
    """
    Update an IVR script
    """
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Build dynamic update query
        updates = []
        values = []
        
        if update.name is not None:
            updates.append("name = %s")
            values.append(update.name)
        
        if update.text is not None:
            updates.append("text = %s")
            values.append(update.text)
        
        if update.voice is not None:
            updates.append("voice = %s")
            values.append(update.voice)
        
        if update.is_active is not None:
            updates.append("is_active = %s")
            values.append(update.is_active)
        
        if not updates:
            raise HTTPException(status_code=400, detail="No fields to update")
        
        updates.append("updated_at = NOW()")
        values.append(script_type)
        
        query = f"""
            UPDATE ivr_scripts 
            SET {', '.join(updates)}
            WHERE script_type = %s
            RETURNING script_type, name, text, voice, is_active, audio_url, updated_at
        """
        
        cur.execute(query, values)
        row = cur.fetchone()
        conn.commit()
        
        if not row:
            raise HTTPException(status_code=404, detail=f"Script not found: {script_type}")
        
        return {
            "status": "success",
            "message": "Script updated successfully",
            "data": {
                "script_type": row["script_type"],
                "name": row["name"],
                "text": row["text"],
                "voice": row["voice"],
                "is_active": row["is_active"],
                "audio_url": row["audio_url"],
                "updated_at": row["updated_at"].isoformat() if row["updated_at"] else None
            }
        }
    finally:
        cur.close()
        conn.close()


def get_wav_duration(file_path: str) -> int:
    """Get duration of WAV file in seconds"""
    try:
        import wave
        with wave.open(file_path, 'rb') as wav_file:
            frames = wav_file.getnframes()
            rate = wav_file.getframerate()
            return int(frames / rate)
    except Exception as e:
        print(f"[IVR] Error getting duration: {e}")
        return 0


@router.post("/recording-complete")
async def recording_complete(
    uuid: str = Form(...),
    pin: str = Form(...),
    zone: str = Form(...),
    status: str = Form("completed"),
    fail_reason: str = Form(None),
):
    """
    Called by FreeSWITCH Lua script when recording is confirmed.
    Records the outcome of the call in announcement_logs.

    `status` is whatever pas_confirm.lua observed: "completed" when the amplifier accepted
    the announcement, "failed" (with fail_reason="amp_rejected") when it refused or was
    unreachable. It still DEFAULTS to "completed" for older callers, which is exactly why
    the downgrade guard below exists.
    """
    import os
    from datetime import datetime

    # Never log the PIN. This goes to the pas-api PM2 log, which collect-diagnostics.sh
    # dumps into the support bundle. Officer name resolution happens via the DB lookup
    # below, so the PIN's value has no diagnostic use here — only whether one was sent.
    print(f"[IVR] Recording complete for UUID: {uuid}, PIN: {_mask_pin(pin)}, Zone: {zone}, "
          f"status={status}, fail_reason={fail_reason}")
    
    # Get recording duration
    recording_path = f"/shared/recordings/ann_{uuid}.wav"
    duration = get_wav_duration(recording_path)
    print(f"[IVR] Recording duration: {duration}s")
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Check if log entry exists for this call
        cur.execute(
            """
            SELECT id, status FROM announcement_logs 
            WHERE call_uuid = %s
            """,
            (uuid,)
        )
        row = cur.fetchone()
        
        if row:
            # NEVER downgrade a recorded failure to success.
            #
            # This endpoint races esl_listener.py, which writes the CHANNEL_HANGUP outcome.
            # If the listener gets there first with 'failed', a blind UPDATE here would
            # overwrite it and the dashboard would show a green "Completed" for an
            # announcement the amplifier refused. The recording metadata (file_path,
            # duration) is still worth storing either way, so only the status is guarded.
            keep_existing = row['status'] == 'failed' and status != 'failed'
            if keep_existing:
                print(f"[IVR] Log {row['id']} is already 'failed' — keeping it, "
                      f"ignoring status={status}")
                cur.execute(
                    """
                    UPDATE announcement_logs
                    SET file_path = %s, duration_seconds = %s
                    WHERE id = %s
                    RETURNING id
                    """,
                    (f"/shared/recordings/ann_{uuid}.wav", duration, row['id'])
                )
            else:
                cur.execute(
                    """
                    UPDATE announcement_logs
                    SET status = %s, file_path = %s, duration_seconds = %s,
                        fail_reason = COALESCE(%s, fail_reason)
                    WHERE id = %s
                    RETURNING id
                    """,
                    (status, f"/shared/recordings/ann_{uuid}.wav", duration,
                     fail_reason, row['id'])
                )
            conn.commit()
            print(f"[IVR] Updated log {row['id']} to status="
                  f"{row['status'] if keep_existing else status}")
            return {"status": "success", "message": "Recording completion logged", "log_id": row['id']}
        else:
            # No log entry found - this might happen if call was made directly to ext 9090
            # Try to find passkey and zone from respective tables
            cur.execute(
                """
                SELECT p.id as passkey_id, z.id as zone_id, p.client_id
                FROM passkeys p
                CROSS JOIN zones z
                WHERE p.passkey = %s AND z.zone_number = %s
                LIMIT 1
                """,
                (pin, zone)
            )
            mapping = cur.fetchone()
            
            if mapping:
                # Create a log entry
                cur.execute(
                    """
                    INSERT INTO announcement_logs
                    (client_id, passkey_id, zone_id, call_uuid, status, file_path, duration_seconds, fail_reason, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    RETURNING id
                    """,
                    (
                        mapping['client_id'],
                        mapping['passkey_id'],
                        mapping['zone_id'],
                        uuid,
                        status,
                        f"/shared/recordings/ann_{uuid}.wav",
                        duration,
                        fail_reason
                    )
                )
                conn.commit()
                log_id = cur.fetchone()['id']
                print(f"[IVR] Created log entry {log_id} for completed recording")
                return {"status": "success", "message": "Recording completion logged", "log_id": log_id}
            else:
                print(f"[IVR] Warning: No mapping found for PIN={_mask_pin(pin)}, Zone={zone}")
                # Still create a log entry without foreign key references
                cur.execute(
                    """
                    INSERT INTO announcement_logs
                    (call_uuid, status, file_path, duration_seconds, fail_reason, created_at)
                    VALUES (%s, %s, %s, %s, %s, NOW())
                    RETURNING id
                    """,
                    (uuid, status, f"/shared/recordings/ann_{uuid}.wav", duration, fail_reason)
                )
                conn.commit()
                log_id = cur.fetchone()['id']
                print(f"[IVR] Created log entry {log_id} without foreign keys")
                return {"status": "success", "message": "Recording completion logged (no PIN/Zone mapping)", "log_id": log_id}
    finally:
        cur.close()
        conn.close()


@router.post("/scripts/sync-with-tts")
async def sync_scripts_with_tts():
    """
    Sync IVR scripts with TTS service
    Generates audio for all active scripts and updates audio_url
    """
    from .tts_service import generate_voice
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Get all active scripts
        cur.execute(
            """
            SELECT script_type, text, voice
            FROM ivr_scripts
            WHERE is_active = true
            """
        )
        
        rows = cur.fetchall()
        results = []
        
        for row in rows:
            # Generate TTS audio
            result = generate_voice(
                text=row["text"],
                voice_profile=row["voice"],
                format_type="ivr",
                use_cache=True
            )
            
            if result["status"] == "success":
                # Update audio_url in database
                cur.execute(
                    """
                    UPDATE ivr_scripts
                    SET audio_url = %s, cache_key = %s, updated_at = NOW()
                    WHERE script_type = %s
                    """,
                    (result["url"], result.get("cache_key"), row["script_type"])
                )
                conn.commit()
                
                results.append({
                    "script_type": row["script_type"],
                    "status": "success",
                    "audio_url": result["url"]
                })
            else:
                results.append({
                    "script_type": row["script_type"],
                    "status": "error",
                    "message": result["message"]
                })
        
        return {
            "status": "success",
            "data": results
        }
    finally:
        cur.close()
        conn.close()
