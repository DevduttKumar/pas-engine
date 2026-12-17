"""
PAS Engine - Platform Announcement System API

Observability:
- Structured JSON logging
- /health, /ready, /live endpoints
- SNMP v3 alerting for NMS integration (down/threshold alerts)
"""

import asyncio
import os
import time
from contextlib import asynccontextmanager

from dotenv import load_dotenv

# Load pas-backend/.env into os.environ so the app is self-sufficient regardless
# of how it is launched (uvicorn --env-file, shell export, PM2). No-op if absent.
load_dotenv()

from fastapi import FastAPI, HTTPException, Request, Form
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import psycopg2

# Import monitoring modules
from .monitoring import (
    setup_logging,
    get_logger,
    metrics_middleware,
)
from .monitoring.metrics import set_app_info
from .monitoring.snmp_alerts import notify_config_change

# SNMP alerting is optional
try:
    from .monitoring import init_alert_manager
    _snmp_available = True
except ImportError:
    _snmp_available = False
    init_alert_manager = None
from .monitoring.routes import router as monitoring_router

# Import app modules
from .auth import router as auth_router
from .tts_routes import router as tts_router
from .dashboard_monitoring import router as dashboard_monitoring_router
from .ivr_routes import router as ivr_router
from .settings_routes import router as settings_router
from .setup_routes import router as setup_router
from .broadcast_routes import router as broadcast_router
from .db import get_db_connection

# Setup structured logging
setup_logging(level=os.getenv('LOG_LEVEL', 'INFO'))
logger = get_logger('pas.main')


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler"""
    # Startup
    logger.info("PAS Engine starting up...")
    
    # Set app info for metrics
    set_app_info(
        version="3.1.0",
        environment=os.getenv('ENVIRONMENT', 'production')
    )
    
    # Initialize SNMP alert manager (if available)
    if _snmp_available and init_alert_manager:
        init_alert_manager()
        logger.info("SNMP alert manager initialized")
    else:
        logger.info("SNMP alerting not available")
    
    # Initialize and start storage monitoring
    try:
        from .monitoring import init_storage_monitor, get_storage_monitor
        storage_monitor = init_storage_monitor(
            check_interval_minutes=15,  # 15 min keeps periodic disk/object scan cost low on a Pi
            auto_cleanup_enabled=False,  # Manual cleanup only
        )
        await storage_monitor.start_monitoring()
        logger.info("Storage monitoring started (75% threshold alert)")
    except Exception as e:
        logger.error(f"Failed to start storage monitoring: {e}")
    
    # Initialize and start health-based alerting
    try:
        from .monitoring.health_alerts import start_health_monitoring
        await start_health_monitoring()
        logger.info("Health-based alert monitoring started (SNMP traps on service failure)")
    except Exception as e:
        logger.error(f"Failed to start health alert monitoring: {e}")

    # Attach to FreeSWITCH's event stream so the dashboard's "FreeSWITCH Logs" filter has
    # something to show. It retries on its own — FreeSWITCH is normally still starting when
    # we get here — so nothing to wait for.
    fs_log_task = None
    try:
        from .fs_event_logs import freeswitch_log_listener
        fs_log_task = asyncio.create_task(freeswitch_log_listener())
        logger.info("FreeSWITCH event logging task started")
    except Exception as e:
        logger.error(f"Failed to start FreeSWITCH event logging: {e}")
    
    yield

    # Shutdown
    logger.info("PAS Engine shutting down...")

    # Stop FreeSWITCH event logging
    if fs_log_task:
        fs_log_task.cancel()
        try:
            await fs_log_task
        except (asyncio.CancelledError, Exception):
            pass
        logger.info("FreeSWITCH event logging stopped")

    # Stop storage monitoring
    try:
        from .monitoring import get_storage_monitor
        storage_monitor = get_storage_monitor()
        await storage_monitor.stop_monitoring()
        logger.info("Storage monitoring stopped")
    except Exception as e:
        logger.error(f"Error stopping storage monitoring: {e}")
    
    # Stop health alert monitoring
    try:
        from .monitoring.health_alerts import stop_health_monitoring
        await stop_health_monitoring()
        logger.info("Health alert monitoring stopped")
    except Exception as e:
        logger.error(f"Error stopping health alert monitoring: {e}")


# Create FastAPI app
app = FastAPI(
    title="PAS Engine Multi-Tenant Dashboard",
    description="Platform Announcement System with enterprise observability",
    version="3.1.0",
    lifespan=lifespan,
)

# --- CORS SETUP ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Length", "Content-Range", "Content-Type"],
)

# Add metrics middleware
app.add_middleware(metrics_middleware())

# --- API Request Logging Middleware ---
from .dashboard_monitoring import add_api_log

@app.middleware("http")
async def log_api_requests(request, call_next):
    """Log all API requests to dashboard monitoring"""
    start_time = time.time()
    
    response = await call_next(request)
    
    duration_ms = (time.time() - start_time) * 1000
    
    # Log dashboard API requests
    if request.url.path.startswith('/api/dashboard/'):
        try:
            add_api_log(
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
                client_ip=request.client.host if request.client else None
            )
        except Exception as e:
            print(f"[API LOG ERROR] {e}")
    
    return response

# --- ROUTES ---
app.include_router(auth_router, prefix="/api/auth", tags=["Authentication"])
app.include_router(tts_router)
app.include_router(ivr_router)
app.include_router(monitoring_router)
app.include_router(dashboard_monitoring_router)
app.include_router(settings_router)
app.include_router(setup_router)
app.include_router(broadcast_router)


# --- MODELS ---
class PasskeyCreate(BaseModel):
    client_id: int
    name: str
    passkey: str


class PasskeyUpdate(BaseModel):
    name: str | None = None
    passkey: str | None = None
    is_active: bool | None = None


def validate_officer_pin(pin: str) -> str | None:
    """Officer PINs must be EXACTLY 4 digits. Returns an error string, or None.

    This is not a policy choice — the IVR cannot collect anything else. The dialplan
    reads at most 4 digits (`play_and_get_digits 0 4 …` in pas_ivr.xml), and when fewer
    arrive pin_auth.lua routes to pas_get_remaining_pin, which tops the entry up to
    exactly 4. The verifier therefore never receives a 5+ digit PIN, so one stored here
    could be created but never used: every attempt would be rejected as invalid.

    Enforced server-side as well as in the dashboard so no client (or curl) can store an
    unusable PIN.
    """
    import re as _re

    pin = str(pin or '').strip()
    if not _re.fullmatch(r"\d{4}", pin):
        return "PIN must be exactly 4 digits (the IVR cannot accept any other length)"
    return None


# --- ENDPOINTS ---

@app.get("/")
def read_root():
    return {
        "message": "PAS Engine API is Live! 🚀",
        "version": "3.1.0",
        "observability": {
            "metrics": "/metrics",
            "health": "/health",
            "traces": "http://localhost:16686",
            "logs": "http://localhost:3001",
        }
    }


# Legacy health endpoint (replaced by /health from monitoring routes)
@app.get("/api/health-legacy")
def health_legacy():
    return {"status": "healthy", "note": "Use /health for full health check"}


@app.get("/api/logs")
def get_announcement_logs(page: int = 1, limit: int = 20):
    """
    Get announcement logs with pagination
    
    Args:
        page: Page number (1-based)
        limit: Number of items per page (default 20)
    """
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Calculate offset
    offset = (page - 1) * limit
    
    # Get total count
    cur.execute("SELECT COUNT(*) as total FROM announcement_logs;")
    result = cur.fetchone()
    total_count = result['total'] if isinstance(result, dict) else result[0]
    
    # Get paginated logs
    query = """
        SELECT
            al.id, al.call_uuid, pk.name as officer_name,
            z.zone_name, al.status, al.created_at, al.duration_seconds,
            al.caller_number, al.fail_reason
        FROM announcement_logs al
        LEFT JOIN passkeys pk ON al.passkey_id = pk.id
        LEFT JOIN zones z ON al.zone_id = z.id
        ORDER BY al.created_at DESC
        LIMIT %s OFFSET %s;
    """
    cur.execute(query, (limit, offset))
    logs = cur.fetchall()
    cur.close()
    conn.close()
    
    # Calculate pagination info
    total_pages = (total_count + limit - 1) // limit  # Ceiling division
    
    return {
        "status": "success",
        "data": logs,
        "pagination": {
            "page": page,
            "limit": limit,
            "total_count": total_count,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_prev": page > 1
        }
    }


@app.get("/api/passkeys")
def get_passkeys():
    conn = get_db_connection()
    cur = conn.cursor()
    # Include passkey for admin management (PIN is needed for edit functionality)
    cur.execute("SELECT id, name, passkey, client_id, is_active FROM passkeys;")
    data = cur.fetchall()
    cur.close()
    conn.close()
    return {"status": "success", "data": data}


@app.post("/api/passkeys")
def create_passkey(payload: PasskeyCreate):
    err = validate_officer_pin(payload.passkey)
    if err:
        return {"status": "error", "message": err}
    # Store the NORMALISED value. The IVR looks the PIN up by exact match, so a stored
    # ' 1234 ' would never match the '1234' the dialplan submits.
    pin = str(payload.passkey or '').strip()
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO passkeys (client_id, name, passkey, is_active) VALUES (%s, %s, %s, TRUE) RETURNING id, name, client_id, is_active;",
            (payload.client_id, payload.name, pin)
        )
        new_passkey = cur.fetchone()
        conn.commit()
        notify_config_change("User added", payload.name)
        return {"status": "success", "data": new_passkey}
    except psycopg2.IntegrityError as e:
        conn.rollback()
        return {"status": "error", "message": "Passkey already exists or invalid data"}
    except Exception as e:
        conn.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        cur.close()
        conn.close()


@app.get("/api/passkeys/{passkey_id}")
def get_passkey(passkey_id: int):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT id, name, client_id, is_active FROM passkeys WHERE id = %s;",
        (passkey_id,)
    )
    data = cur.fetchone()
    cur.close()
    conn.close()
    if not data:
        raise HTTPException(status_code=404, detail="Passkey not found")
    return {"status": "success", "data": data}


@app.put("/api/passkeys/{passkey_id}")
def update_passkey(passkey_id: int, payload: PasskeyUpdate):
    # Only when a PIN is actually being set — an admin renaming or deactivating a user
    # whose PIN predates this rule must not be blocked by it.
    if payload.passkey is not None:
        err = validate_officer_pin(payload.passkey)
        if err:
            return {"status": "error", "message": err}
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        # Build dynamic update query
        updates = []
        values = []
        if payload.name is not None:
            updates.append("name = %s")
            values.append(payload.name)
        if payload.passkey is not None:
            updates.append("passkey = %s")
            values.append(str(payload.passkey).strip())   # normalised — see create_passkey
        if payload.is_active is not None:
            updates.append("is_active = %s")
            values.append(payload.is_active)
        
        if not updates:
            return {"status": "error", "message": "No fields to update"}
        
        values.append(passkey_id)
        query = f"UPDATE passkeys SET {', '.join(updates)} WHERE id = %s RETURNING id, name, client_id, is_active;"
        cur.execute(query, values)
        updated = cur.fetchone()
        conn.commit()
        
        if not updated:
            raise HTTPException(status_code=404, detail="Passkey not found")

        notify_config_change("User updated", f"id={passkey_id}")
        return {"status": "success", "data": updated}
    except Exception as e:
        conn.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        cur.close()
        conn.close()


@app.delete("/api/passkeys/{passkey_id}")
def delete_passkey(passkey_id: int):
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        # Soft delete - set is_active to FALSE
        cur.execute(
            "UPDATE passkeys SET is_active = FALSE WHERE id = %s RETURNING id;",
            (passkey_id,)
        )
        result = cur.fetchone()
        conn.commit()
        
        if not result:
            raise HTTPException(status_code=404, detail="Passkey not found")
        
        notify_config_change("User deactivated", f"id={passkey_id}")
        return {"status": "success", "message": "Passkey deactivated"}
    except Exception as e:
        conn.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        cur.close()
        conn.close()


@app.post("/api/passkeys/verify")
def verify_passkey(pin: str = Form(...)):
    """
    Verify if a passkey (PIN) is valid.
    Called by FreeSWITCH Lua script during IVR authentication.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT id, name, client_id, is_active FROM passkeys WHERE passkey = %s AND is_active = TRUE;",
            (pin,)
        )
        passkey = cur.fetchone()
        
        if passkey:
            return {
                "status": "success", 
                "valid": True,
                "data": {
                    "id": passkey['id'],
                    "name": passkey['name'],
                    "client_id": passkey['client_id']
                }
            }
        else:
            return {"status": "success", "valid": False}
    except Exception as e:
        return {"status": "error", "message": str(e), "valid": False}
    finally:
        cur.close()
        conn.close()


# ==========================================
# CALL RECORDINGS API
# ==========================================

@app.get("/api/recordings/{call_uuid}")
async def get_recording(call_uuid: str):
    """
    Serve call recording audio file by call UUID
    Looks for files in /shared/recordings/ directory
    """
    from fastapi.responses import FileResponse
    from pathlib import Path
    
    # Possible recording paths
    recordings_dir = Path("/shared/recordings")
    local_recordings_dir = Path("recordings")
    
    # Try different filename patterns
    possible_files = [
        recordings_dir / f"ann_{call_uuid}.wav",
        recordings_dir / f"{call_uuid}.wav",
        recordings_dir / f"ann_{call_uuid}.mp3",
        recordings_dir / f"{call_uuid}.mp3",
        local_recordings_dir / f"ann_{call_uuid}.wav",
        local_recordings_dir / f"{call_uuid}.wav",
    ]
    
    for file_path in possible_files:
        if file_path.exists():
            return FileResponse(
                file_path,
                media_type="audio/wav" if file_path.suffix == ".wav" else "audio/mpeg",
                headers={
                    "Content-Disposition": f"inline; filename={file_path.name}",
                    "Cache-Control": "public, max-age=86400"
                }
            )
    
    raise HTTPException(status_code=404, detail=f"Recording not found for call {call_uuid}")


@app.options("/api/logs/{log_id}/recording")
async def options_log_recording(log_id: int):
    """Handle CORS preflight for recording endpoint"""
    from fastapi.responses import Response
    return Response(
        status_code=200,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
            "Access-Control-Allow-Headers": "Range, Accept, Content-Type, Origin",
            "Access-Control-Max-Age": "86400",
            "Access-Control-Expose-Headers": "Content-Length, Content-Range, Content-Type, Accept-Ranges",
            "Vary": "Origin"
        }
    )


@app.get("/api/logs/{log_id}/recording")
@app.head("/api/logs/{log_id}/recording")
async def get_log_recording(log_id: int):
    """
    Get recording for a specific announcement log entry
    """
    from pathlib import Path
    from fastapi.responses import FileResponse
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Get the call_uuid for this log entry
        cur.execute(
            "SELECT call_uuid FROM announcement_logs WHERE id = %s",
            (log_id,)
        )
        result = cur.fetchone()
        
        if not result:
            raise HTTPException(status_code=404, detail="Log entry not found")
        
        call_uuid = result['call_uuid']
        
        # Look for recording file
        recordings_dirs = [Path("/shared/recordings"), Path("recordings")]
        possible_patterns = [f"ann_{call_uuid}", call_uuid]
        possible_extensions = [".wav", ".mp3"]
        
        for directory in recordings_dirs:
            for pattern in possible_patterns:
                for ext in possible_extensions:
                    file_path = directory / f"{pattern}{ext}"
                    if file_path.exists():
                        return FileResponse(
                            file_path,
                            media_type="audio/wav" if ext == ".wav" else "audio/mpeg",
                            filename=file_path.name
                        )
        
        raise HTTPException(status_code=404, detail=f"Recording not found for this call")
        
    finally:
        cur.close()
        conn.close()


def validate_zone_delivery(payload: dict) -> str | None:
    """Validate the zone's delivery method fields. Returns an error string or None.

    Broadcasting is RTP-only (the amp has no SIP stack):
      'rtp_unicast'   — needs the amp's ip_address (a normal host address).
      'rtp_multicast' — needs a multicast group in 224-239.x.x.x (239/8
                        site-local recommended).

    The amplifier is driven over its native protocol: a control session on TCP
    9999 identified by [USER][ZONE], then RTP L16 audio. ZONE is derived from
    the zone number (zone 4 -> ZONE04), so zone_number must be numeric and match
    the amplifier's own zone number. amp_zone_name overrides that for a unit
    that does not follow the convention; amp_source_name (the "user" slot on the
    amp) defaults to PSB01.
    """
    import ipaddress
    import re as _re

    mode = payload.get('broadcast_mode', 'rtp_unicast')
    if mode not in ('rtp_unicast', 'rtp_multicast'):
        return f"Invalid broadcast_mode '{mode}' (must be 'rtp_unicast' or 'rtp_multicast')"

    zn = str(payload.get('zone_number', '') or '').strip()
    if zn and not _re.fullmatch(r"\d{1,10}", zn):
        return ("Zone number must be numeric and match the amplifier's zone number "
                "(amplifier named ZONE04 -> zone 4)")

    user = str(payload.get('amp_source_name') or 'PSB01').strip()
    if not _re.fullmatch(r"[A-Za-z0-9_-]{1,32}", user):
        return f"Invalid amplifier user name '{user}' (letters, digits, - and _ only)"

    override = str(payload.get('amp_zone_name') or '').strip()
    if override and not _re.fullmatch(r"[A-Za-z0-9_-]{1,64}", override):
        return f"Invalid amplifier zone name '{override}'"

    def parse_ip(value, label):
        try:
            return ipaddress.IPv4Address(value)
        except Exception:
            return None

    if mode == 'rtp_unicast':
        addr = (payload.get('ip_address') or '').strip()
        if not addr:
            return "Unicast mode requires the amplifier's IP address"
        ip = parse_ip(addr, 'ip_address')
        if ip is None:
            return f"'{addr}' is not a valid IPv4 address"
        if ip.is_multicast:
            return f"'{addr}' is a multicast group — use Multicast mode for group addresses"
    else:
        addr = (payload.get('rtp_address') or '').strip()
        if not addr:
            return "Multicast mode requires an RTP group address (e.g. 239.1.1.3)"
        ip = parse_ip(addr, 'rtp_address')
        if ip is None:
            return f"'{addr}' is not a valid IPv4 address"
        if not ip.is_multicast:
            return f"'{addr}' is not a multicast address (use 239.x.x.x)"

    port = payload.get('rtp_port') or 5004
    try:
        port = int(port)
    except (TypeError, ValueError):
        return "rtp_port must be a number"
    if not (1 <= port <= 65535):
        return "rtp_port must be between 1 and 65535"
    return None


@app.get("/api/zones")
def get_zones():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT
            z.id,
            z.zone_number,
            z.zone_name,
            z.client_id,
            z.sip_extension,
            z.ip_address,
            z.broadcast_mode,
            z.rtp_address,
            z.rtp_port,
            z.rtp_sender,
            z.amp_source_name,
            z.amp_zone_name,
            z.amp_control_port,
            z.is_active,
            c.name as client_name
        FROM zones z
        LEFT JOIN clients c ON z.client_id = c.id
        ORDER BY z.id;
    """)
    data = cur.fetchall()
    cur.close()
    conn.close()
    return {"status": "success", "data": data}


@app.post("/api/zones")
def create_zone(payload: dict):
    err = validate_zone_delivery(payload)
    if err:
        return {"status": "error", "message": err}
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO zones (client_id, zone_number, zone_name, sip_extension, ip_address, broadcast_mode, rtp_address, rtp_port, rtp_sender, amp_source_name, amp_zone_name, is_active) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE) RETURNING id, zone_number, zone_name, client_id, sip_extension, ip_address, broadcast_mode, rtp_address, rtp_port, rtp_sender, amp_source_name, amp_zone_name, is_active;",
            (payload.get('client_id', 1), payload['zone_number'], payload['zone_name'],
             payload.get('sip_extension'), payload.get('ip_address'),
             payload.get('broadcast_mode', 'rtp_unicast'), payload.get('rtp_address'),
             payload.get('rtp_port') or 5009, payload.get('rtp_sender', 'auto'),
             (payload.get('amp_source_name') or 'PSB01').strip(),
             (payload.get('amp_zone_name') or '').strip() or None)
        )
        new_zone = cur.fetchone()
        conn.commit()
        notify_config_change("Zone added", payload.get('zone_name', ''))
        return {"status": "success", "data": new_zone}
    except Exception as e:
        conn.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        cur.close()
        conn.close()


@app.put("/api/zones/{zone_id}")
def update_zone(zone_id: int, payload: dict):
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        # Build dynamic update query
        updates = []
        values = []
        if 'zone_number' in payload:
            updates.append("zone_number = %s")
            values.append(payload['zone_number'])
        if 'zone_name' in payload:
            updates.append("zone_name = %s")
            values.append(payload['zone_name'])
        if 'is_active' in payload:
            updates.append("is_active = %s")
            values.append(payload['is_active'])
        if 'sip_extension' in payload:
            updates.append("sip_extension = %s")
            values.append(payload['sip_extension'])
        if 'ip_address' in payload:
            updates.append("ip_address = %s")
            values.append(payload['ip_address'])
        if 'broadcast_mode' in payload:
            err = validate_zone_delivery(payload)
            if err:
                return {"status": "error", "message": err}
            updates.append("broadcast_mode = %s")
            values.append(payload['broadcast_mode'])
        if 'rtp_address' in payload:
            updates.append("rtp_address = %s")
            values.append(payload['rtp_address'])
        if 'rtp_port' in payload:
            updates.append("rtp_port = %s")
            values.append(payload['rtp_port'] or 5009)
        if 'rtp_sender' in payload:
            updates.append("rtp_sender = %s")
            values.append(payload['rtp_sender'] or 'auto')
        if 'amp_source_name' in payload or 'amp_zone_name' in payload or 'zone_number' in payload:
            err = validate_zone_delivery(payload)
            if err:
                return {"status": "error", "message": err}
        if 'amp_source_name' in payload:
            updates.append("amp_source_name = %s")
            values.append((payload['amp_source_name'] or 'PSB01').strip())
        if 'amp_zone_name' in payload:
            updates.append("amp_zone_name = %s")
            values.append((payload['amp_zone_name'] or '').strip() or None)

        if not updates:
            return {"status": "error", "message": "No fields to update"}

        values.append(zone_id)
        query = f"UPDATE zones SET {', '.join(updates)} WHERE id = %s RETURNING id, zone_number, zone_name, client_id, sip_extension, ip_address, broadcast_mode, rtp_address, rtp_port, rtp_sender, amp_source_name, amp_zone_name, is_active;"
        cur.execute(query, values)
        updated = cur.fetchone()
        conn.commit()
        
        if not updated:
            raise HTTPException(status_code=404, detail="Zone not found")

        notify_config_change("Zone updated", f"id={zone_id}")
        return {"status": "success", "data": updated}
    except Exception as e:
        conn.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        cur.close()
        conn.close()


@app.delete("/api/zones/{zone_id}")
def delete_zone(zone_id: int):
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        # Soft delete - set is_active to FALSE
        cur.execute(
            "UPDATE zones SET is_active = FALSE WHERE id = %s RETURNING id;",
            (zone_id,)
        )
        result = cur.fetchone()
        conn.commit()
        
        if not result:
            raise HTTPException(status_code=404, detail="Zone not found")
        
        notify_config_change("Zone deactivated", f"id={zone_id}")
        return {"status": "success", "message": "Zone deactivated"}
    except Exception as e:
        conn.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        cur.close()
        conn.close()


@app.post("/api/zones/verify")
def verify_zone(zone_number: str = Form(...)):
    """
    Verify if a zone number is valid and active.
    Called by FreeSWITCH Lua script during IVR zone selection.
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT id, zone_number, zone_name, client_id, sip_extension, ip_address, broadcast_mode, rtp_address, rtp_port FROM zones WHERE zone_number = %s AND is_active = TRUE;",
            (zone_number,)
        )
        zone = cur.fetchone()

        if zone:
            return {
                "status": "success",
                "valid": True,
                "sip_extension": zone['sip_extension'],
                # Amp IP for DIRECT SIP origination (Pi -> amp, no registration).
                "ip_address": zone['ip_address'],
                # Delivery method (RTP-only; the amp has no SIP stack).
                # zone_auth.lua regex-parses these flat fields; the broadcast
                # scripts hand every zone to the API's RTP broadcaster, which
                # resolves unicast (ip_address) vs multicast (rtp_address).
                "broadcast_mode": zone.get('broadcast_mode') or 'rtp_unicast',
                "rtp_address": zone['rtp_address'],
                "rtp_port": zone['rtp_port'],
                "data": {
                    "id": zone['id'],
                    "zone_number": zone['zone_number'],
                    "zone_name": zone['zone_name'],
                    "client_id": zone['client_id'],
                    "sip_extension": zone['sip_extension'],
                    "ip_address": zone['ip_address']
                }
            }
        else:
            return {"status": "success", "valid": False}
    except Exception as e:
        return {"status": "error", "message": str(e), "valid": False}
    finally:
        cur.close()
        conn.close()


@app.get("/api/zones/{zone_number}/status")
def get_zone_status(zone_number: str):
    """
    Get real-time status of a zone for live broadcast checks.
    Returns online/offline status and active broadcast session if any.
    """
    import redis
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Check if zone exists and is active
        cur.execute(
            "SELECT id, zone_number, zone_name, client_id FROM zones WHERE zone_number = %s AND is_active = TRUE;",
            (zone_number,)
        )
        zone = cur.fetchone()
        
        if not zone:
            return {"status": "error", "message": "Zone not found", "online": False}
        
        # Check Redis for zone lock (active broadcast)
        try:
            r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
            lock_key = f"pas:broadcast:zone:{zone_number}:lock"
            heartbeat_key = f"pas:broadcast:zone:{zone_number}:heartbeat"
            
            lock_value = r.get(lock_key)
            last_heartbeat = r.get(heartbeat_key)
            
            is_locked = lock_value is not None
            
            # Check if heartbeat is stale (older than 60 seconds)
            is_stale = False
            if last_heartbeat:
                try:
                    heartbeat_time = int(last_heartbeat)
                    if int(time.time()) - heartbeat_time > 60:
                        is_stale = True
                        # Clean up stale lock
                        r.delete(lock_key)
                        r.delete(heartbeat_key)
                        is_locked = False
                except:
                    pass
            
            return {
                "status": "success",
                "online": True,
                "zone": {
                    "id": zone['id'],
                    "zone_number": zone['zone_number'],
                    "zone_name": zone['zone_name']
                },
                "broadcast": {
                    "active": is_locked and not is_stale,
                    "session": lock_value if is_locked else None,
                    "stale": is_stale
                }
            }
            
        except Exception as e:
            # Redis not available, assume zone is online but can't verify lock
            return {
                "status": "success",
                "online": True,
                "zone": {
                    "id": zone['id'],
                    "zone_number": zone['zone_number'],
                    "zone_name": zone['zone_name']
                },
                "broadcast": {
                    "active": False,
                    "error": str(e)
                }
            }
            
    except Exception as e:
        return {"status": "error", "message": str(e), "online": False}
    finally:
        cur.close()
        conn.close()


@app.post("/api/broadcast/notify")
async def broadcast_notify(
    zone: str = Form(...),
    session: str = Form(...),
    status: str = Form(...),
    caller: str = Form(default="unknown")
):
    """
    Receive broadcast status notifications from FreeSWITCH.
    Used to track active broadcasts and log broadcast events.
    """
    import redis
    
    logger.info(f"Broadcast notification: zone={zone}, session={session}, status={status}, caller={caller}")
    
    try:
        # Log the broadcast event to database
        conn = get_db_connection()
        cur = conn.cursor()
        
        if status == "started":
            # Insert broadcast start record
            cur.execute(
                """
                INSERT INTO broadcast_sessions (session_id, zone_number, caller_id, started_at, status)
                VALUES (%s, %s, %s, NOW(), 'active')
                ON CONFLICT (session_id) DO UPDATE SET 
                    zone_number = EXCLUDED.zone_number,
                    status = 'active',
                    started_at = NOW()
                """,
                (session, zone, caller)
            )
        elif status == "ended":
            # Update broadcast end record
            cur.execute(
                """
                UPDATE broadcast_sessions 
                SET ended_at = NOW(), status = 'completed'
                WHERE session_id = %s
                """,
                (session,)
            )
            
            # Clear Redis lock
            try:
                r = redis.Redis(host='localhost', port=6379, db=0)
                lock_key = f"pas:broadcast:zone:{zone}:lock"
                r.delete(lock_key)
            except:
                pass
        
        conn.commit()
        cur.close()
        conn.close()
        
        return {"status": "success", "message": f"Broadcast {status} recorded"}
        
    except Exception as e:
        logger.error(f"Error recording broadcast notification: {e}")
        return {"status": "error", "message": str(e)}


@app.get("/api/broadcast/active")
def get_active_broadcasts():
    """Get list of currently active broadcasts from Redis"""
    import redis
    
    try:
        r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
        
        # Find all broadcast locks
        active_broadcasts = []
        for key in r.scan_iter(match="pas:broadcast:zone:*:lock"):
            zone = key.split(":")[3]
            session = r.get(key)
            heartbeat = r.get(f"pas:broadcast:zone:{zone}:heartbeat")
            
            active_broadcasts.append({
                "zone": zone,
                "session": session,
                "heartbeat": int(heartbeat) if heartbeat else None
            })
        
        return {"status": "success", "data": active_broadcasts}
        
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/api/broadcast/lock")
async def broadcast_lock(
    zone: str = Form(...),
    session: str = Form(...),
    caller: str = Form(default="unknown")
):
    """
    Attempt to acquire a lock on a zone for live broadcast.
    Called by FreeSWITCH Lua script before starting broadcast.
    """
    import redis
    import time
    
    try:
        r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
        lock_key = f"pas:broadcast:zone:{zone}:lock"
        heartbeat_key = f"pas:broadcast:zone:{zone}:heartbeat"
        
        # Check if lock already exists
        existing_lock = r.get(lock_key)
        if existing_lock:
            # Check if it's stale (no heartbeat for 60 seconds)
            last_heartbeat = r.get(heartbeat_key)
            if last_heartbeat:
                try:
                    if int(time.time()) - int(last_heartbeat) > 60:
                        # Stale lock, clear it
                        r.delete(lock_key)
                        r.delete(heartbeat_key)
                    else:
                        # Active lock exists
                        return {"status": "success", "locked": False, "message": "Zone is busy", "existing": existing_lock}
                except:
                    pass
            else:
                # No heartbeat, assume stale
                r.delete(lock_key)
        
        # Acquire lock
        lock_value = f"{session}:{caller}:{int(time.time())}"
        r.setex(lock_key, 3600, lock_value)  # 1 hour expiry
        r.setex(heartbeat_key, 60, int(time.time()))  # 60 second expiry
        
        logger.info(f"Broadcast lock acquired: zone={zone}, session={session}, caller={caller}")
        return {"status": "success", "locked": True, "session": session}
        
    except Exception as e:
        logger.error(f"Error acquiring broadcast lock: {e}")
        return {"status": "error", "message": str(e), "locked": False}


@app.post("/api/broadcast/unlock")
async def broadcast_unlock(
    zone: str = Form(...),
    session: str = Form(...)
):
    """
    Release a lock on a zone after broadcast ends.
    Called by FreeSWITCH Lua script when broadcast ends.
    """
    import redis
    
    try:
        r = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
        lock_key = f"pas:broadcast:zone:{zone}:lock"
        heartbeat_key = f"pas:broadcast:zone:{zone}:heartbeat"
        
        # Check if we own the lock
        current_lock = r.get(lock_key)
        if current_lock and session in current_lock:
            r.delete(lock_key)
            r.delete(heartbeat_key)
            logger.info(f"Broadcast lock released: zone={zone}, session={session}")
            return {"status": "success", "unlocked": True}
        else:
            return {"status": "success", "unlocked": False, "message": "Lock not owned by this session"}
        
    except Exception as e:
        logger.error(f"Error releasing broadcast lock: {e}")
        return {"status": "error", "message": str(e), "unlocked": False}


@app.get("/api/clients")
def get_clients():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, name FROM clients WHERE is_active = TRUE;")
    data = cur.fetchall()
    cur.close()
    conn.close()
    return {"status": "success", "data": data}


# Log application startup
logger.info(
    "PAS Engine API initialized",
    extra={
        "version": "3.1.0",
        "environment": os.getenv('ENVIRONMENT', 'production'),
    }
)

@app.post("/api/call-log")
def log_call(uuid: str, pin: str, zone: str, status: str):
    """Receive call log from FreeSWITCH Lua script"""
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Get passkey_id from pin
        cur.execute("SELECT id, client_id FROM passkeys WHERE passkey = %s AND is_active = TRUE", (pin,))
        passkey = cur.fetchone()
        
        # Get zone_id from zone number
        cur.execute("SELECT id FROM zones WHERE zone_number = %s AND is_active = TRUE", (zone,))
        zone_row = cur.fetchone()
        
        # Insert announcement log
        cur.execute(
            """INSERT INTO announcement_logs 
               (client_id, passkey_id, zone_id, call_uuid, status, file_path) 
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (passkey['client_id'] if passkey else 1,
             passkey['id'] if passkey else None,
             zone_row['id'] if zone_row else None,
             uuid, status, None)
        )
        conn.commit()
        print(f"[CALL LOG] Logged call {uuid} with status {status}")
        return {"status": "success"}
    except Exception as e:
        conn.rollback()
        print(f"[CALL LOG ERROR] {e}")
        return {"status": "error", "message": str(e)}
    finally:
        cur.close()
        conn.close()
