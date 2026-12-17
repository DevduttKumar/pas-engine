"""Broadcast control — drives the amplifier over its native Autometers protocol.

Called by the FreeSWITCH Lua scripts (BusyBox wget, form-encoded — same pattern
as /api/zones/verify):

  * pas_confirm.lua        -> POST /api/broadcast/start (source=file)  — stream a
                              confirmed recording to the zone's amplifier.
  * pas_live_broadcast.lua -> POST /api/broadcast/start (source=live)  — arm the
                              live sender, return the path FreeSWITCH records the
                              caller's leg into; then POST /api/broadcast/stop.

Every broadcast first opens a control session on the amp (TCP 9999) and only
streams once the amp accepts it. A refusal (wrong zone name, unknown user) is
returned as an error so the Lua side plays an error prompt — never dead air.
"""

import sys
from pathlib import Path

from fastapi import APIRouter, Form

# services/ is a sibling of app/, not a package under it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.rtp_broadcaster import (  # noqa: E402
    AMP_CONTROL_PORT,
    AMP_DEFAULT_SOURCE,
    AmpError,
    amp_zone_name,
    broadcaster,
    container_to_host_path,
    probe_amp,
)

from .db import get_db_connection

router = APIRouter(prefix="/api/broadcast", tags=["Broadcast"])


def _load_amp_zone(zone_number: str):
    """Fetch an active zone and resolve how to address its amplifier.

    Returns ((ip, zone_name, source, control_port), None) or (None, error).
    """
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT zone_number, ip_address, amp_source_name, amp_zone_name, "
            "amp_control_port FROM zones WHERE zone_number = %s AND is_active = TRUE;",
            (zone_number,),
        )
        zone = cur.fetchone()
    finally:
        cur.close()
        conn.close()

    if zone is None:
        return None, f"zone {zone_number} not found or inactive"
    ip = zone.get("ip_address")
    if not ip:
        return None, f"zone {zone_number} has no amplifier IP configured"
    try:
        name = amp_zone_name(zone.get("zone_number"), zone.get("amp_zone_name"))
    except AmpError as e:
        return None, str(e)
    source = zone.get("amp_source_name") or AMP_DEFAULT_SOURCE
    port = int(zone.get("amp_control_port") or AMP_CONTROL_PORT)
    return (ip, name, source, port), None


@router.post("/start")
def start_broadcast(
    zone_number: str = Form(...),
    source: str = Form(...),          # 'file' | 'live'
    file: str = Form(None),           # container path, e.g. /shared/recordings/ann_x.wav
):
    resolved, err = _load_amp_zone(zone_number)
    if err:
        return {"status": "error", "message": err}
    ip, zone_name, amp_user, _control_port = resolved

    try:
        if source == "file":
            if not file:
                return {"status": "error", "message": "source=file requires 'file'"}
            broadcaster.start_file(
                zone_number, ip, container_to_host_path(file),
                zone_name=zone_name, source=amp_user)
            return {"status": "success", "zone": zone_number,
                    "amp": f"{ip} [{amp_user}]/[{zone_name}]"}
        elif source == "live":
            _, capture_path = broadcaster.start_live(
                zone_number, ip, zone_name=zone_name, source=amp_user)
            return {
                "status": "success",
                "zone": zone_number,
                "amp": f"{ip} [{amp_user}]/[{zone_name}]",
                # FreeSWITCH records the caller's leg into this path (.al =
                # headerless 8 kHz a-law via mod_sndfile).
                "fifo": capture_path,
            }
        return {"status": "error", "message": f"unknown source '{source}'"}
    except Exception as e:
        # Loud failure by design: the Lua side plays an error prompt instead of
        # pretending the announcement went out.
        return {"status": "error", "message": str(e)}


@router.post("/stop")
def stop_broadcast(zone_number: str = Form(...)):
    stopped = broadcaster.stop(zone_number)
    return {"status": "success", "stopped": stopped, "zone": zone_number}


@router.get("/active")
def active_broadcasts():
    return {"status": "success", "data": broadcaster.active()}


@router.post("/test")
def test_amp(zone_number: str = Form(...)):
    """Open and close a control session — the dashboard's 'Test connection'.

    Verifies the amplifier IP, the zone name and the user name in one click, so
    a mis-typed name shows as an error at commissioning instead of as silence
    during a real announcement.
    """
    resolved, err = _load_amp_zone(zone_number)
    if err:
        return {"status": "error", "ok": False, "message": err}
    ip, zone_name, amp_user, control_port = resolved
    ok, message = probe_amp(ip, zone_name, amp_user, port=control_port)
    return {
        "status": "success" if ok else "error",
        "ok": ok,
        "message": message,
        "amp": {"ip": ip, "zone_name": zone_name, "user": amp_user},
    }
