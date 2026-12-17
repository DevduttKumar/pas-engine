"""First-login site setup wizard API.

Factory-flashed appliances boot with setup_complete=false. After the admin logs
in, the dashboard shows a blocking wizard until POST /api/setup/complete
succeeds. That endpoint applies the minimum site data needed for SIP IVR +
zone broadcast (dial-in number, zone / amp SIP extension, optional PIN + NTP).
"""
from __future__ import annotations

import os
import re
import socket
import subprocess
from pathlib import Path

import bcrypt
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import require_admin
from . import settings_store
from .db import get_db_connection
from .settings_routes import (
    DIALPLAN_PATH,
    _ENTRY_RE,
    _reload_freeswitch,
    write_dialplan_number,
    NTP_HELPER,
    _NTP_SERVER_RE,
)

router = APIRouter(prefix="/api/setup", tags=["Setup"])


def _is_complete() -> bool:
    return str(settings_store.get("setup_complete", "false")).lower() in ("true", "1", "yes")


def _host_ips() -> list[str]:
    """Best-effort LAN IPv4 list for the amp SIP-registrar checklist."""
    ips: list[str] = []
    try:
        out = subprocess.run(
            ["hostname", "-I"],
            capture_output=True, text=True, timeout=3,
        )
        for token in (out.stdout or "").split():
            if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", token) and not token.startswith("127."):
                if token not in ips:
                    ips.append(token)
    except Exception:
        pass
    if not ips:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(1)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127."):
                ips.append(ip)
        except Exception:
            pass
    return ips


def _zone_count() -> int:
    try:
        conn = get_db_connection(dict_cursor=False)
        cur = conn.cursor()
        try:
            cur.execute("SELECT COUNT(*) FROM zones WHERE is_active = TRUE;")
            return int(cur.fetchone()[0] or 0)
        finally:
            cur.close()
            conn.close()
    except Exception:
        return 0


def _apply_ivr_number(number: str) -> tuple[bool, str]:
    """Rewrite dialplan + persist + reloadxml. Returns (reloaded, message).

    Delegates the write to settings_routes.write_dialplan_number, which rewrites the file
    IN PLACE. This used to do its own temp-file + os.replace() — which silently broke the
    feature, because the dialplan is a single-file Docker bind mount and a rename swaps the
    inode out from under the container. See that function for the full story.
    """
    write_dialplan_number(number)
    settings_store.set_many({"ivr_dialin_number": number})
    return _reload_freeswitch()


def _upsert_zone(
    client_id: int,
    zone_number: str,
    zone_name: str,
    sip_extension: str,
    amp_ip: str | None,
    amp_user: str = "PSB01",
) -> dict:
    conn = get_db_connection(dict_cursor=True)
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT id FROM zones WHERE client_id = %s AND zone_number = %s;",
            (client_id, zone_number),
        )
        row = cur.fetchone()
        if row:
            cur.execute(
                """
                UPDATE zones
                   SET zone_name = %s,
                       sip_extension = %s,
                       ip_address = COALESCE(NULLIF(%s, ''), ip_address),
                       amp_source_name = %s,
                       is_active = TRUE
                 WHERE id = %s
             RETURNING id, zone_number, zone_name, sip_extension, ip_address, amp_source_name;
                """,
                (zone_name, sip_extension, amp_ip or "", amp_user, row["id"]),
            )
        else:
            cur.execute(
                """
                INSERT INTO zones (client_id, zone_number, zone_name, sip_extension,
                                   ip_address, amp_source_name, is_active)
                VALUES (%s, %s, %s, %s, %s, %s, TRUE)
             RETURNING id, zone_number, zone_name, sip_extension, ip_address, amp_source_name;
                """,
                (client_id, zone_number, zone_name, sip_extension,
                 amp_ip or "127.0.0.1", amp_user),
            )
        zone = cur.fetchone()
        conn.commit()
        return dict(zone) if zone else {}
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def _ensure_passkey(client_id: int, name: str, pin: str) -> None:
    conn = get_db_connection(dict_cursor=False)
    cur = conn.cursor()
    try:
        cur.execute("SELECT id FROM passkeys WHERE passkey = %s;", (pin,))
        existing = cur.fetchone()
        if existing:
            cur.execute(
                "UPDATE passkeys SET name = %s, is_active = TRUE, client_id = %s WHERE passkey = %s;",
                (name, client_id, pin),
            )
        else:
            cur.execute(
                """
                INSERT INTO passkeys (client_id, name, passkey, is_active)
                VALUES (%s, %s, %s, TRUE);
                """,
                (client_id, name, pin),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def _change_admin_password(username: str, current_password: str, new_password: str) -> None:
    conn = get_db_connection(dict_cursor=False)
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT id, password_hash FROM admins WHERE username = %s AND is_active = TRUE",
            (username,),
        )
        admin = cur.fetchone()
        if not admin:
            raise HTTPException(status_code=404, detail="Admin user not found")
        stored_hash = admin[1]
        if not bcrypt.checkpw(current_password.encode("utf-8"), stored_hash.encode("utf-8")):
            # 400, not 401: a wrong current password is a validation error, not a dead
            # session. The dashboard logs out on 401, so this must never be 401.
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        new_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        cur.execute(
            "UPDATE admins SET password_hash = %s WHERE username = %s",
            (new_hash, username),
        )
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update password: {e}")
    finally:
        cur.close()
        conn.close()


def _apply_ntp(server: str) -> tuple[bool, str]:
    settings_store.set_many({"ntp_server": server})
    if not os.path.exists(NTP_HELPER):
        return False, f"Saved {server}, but NTP helper is not installed ({NTP_HELPER})"
    try:
        r = subprocess.run(
            ["sudo", "-n", NTP_HELPER, server],
            capture_output=True, text=True, timeout=25,
        )
    except Exception as e:
        return False, f"Saved {server}, but applying failed: {e}"
    if r.returncode == 0:
        return True, r.stdout.strip() or f"Time source set to {server}"
    return False, (r.stderr or r.stdout or "NTP apply failed").strip()[:200]


@router.get("/status")
def setup_status(_admin: dict = Depends(require_admin)):
    """Whether the site wizard is still required, plus hints for the UI."""
    complete = _is_complete()
    return {
        "status": "success",
        "data": {
            "setup_complete": complete,
            "ivr_dialin_number": settings_store.get("ivr_dialin_number") or "9090",
            "amp_ip": settings_store.get("amp_ip") or "",
            "ntp_server": settings_store.get("ntp_server") or "",
            "active_zones": _zone_count(),
            "host_ips": _host_ips(),
            "sip_port": 5060,
        },
    }


class SetupCompleteRequest(BaseModel):
    # Admin password change (strongly recommended on first login)
    current_password: str | None = None
    new_password: str | None = None

    # IVR dial-in (officers call this number)
    ivr_number: str = Field(..., min_length=2, max_length=7)

    # First zone + amplifier. zone_number must match the amplifier's own zone
    # number (amp named ZONE04 -> zone 4), so the site engineer enters it —
    # there is deliberately no default.
    zone_number: str = Field(..., min_length=1, max_length=10)
    zone_name: str = Field(..., min_length=1, max_length=100)
    sip_extension: str = Field(..., min_length=1, max_length=20)
    amp_ip: str | None = None       # zone.ip_address — the amplifier
    amp_user: str | None = None     # amp source/"user" slot, e.g. PSB01

    # Optional officer PIN for IVR auth
    officer_name: str | None = None
    officer_pin: str | None = None

    # Optional NTP (e.g. pool.ntp.org or station master clock)
    ntp_server: str | None = None


@router.post("/complete")
def complete_setup(payload: SetupCompleteRequest, admin: dict = Depends(require_admin)):
    """Apply site configuration and mark setup complete."""
    if _is_complete():
        return {
            "status": "success",
            "message": "Setup already completed",
            "data": {"setup_complete": True, "host_ips": _host_ips()},
        }

    ivr = (payload.ivr_number or "").strip()
    if not re.fullmatch(r"\d{2,7}", ivr):
        raise HTTPException(status_code=400, detail="IVR number must be 2–7 digits")

    zone_number = (payload.zone_number or "").strip()
    if not re.fullmatch(r"\d{1,10}", zone_number):
        raise HTTPException(
            status_code=400,
            detail="Zone number must be numeric and match the amplifier's zone "
                   "number (amplifier named ZONE04 -> zone 4)",
        )
    zone_name = (payload.zone_name or "").strip()
    sip_ext = (payload.sip_extension or "").strip()
    if not zone_name:
        raise HTTPException(status_code=400, detail="Zone name is required")
    if not re.fullmatch(r"\d{2,7}", sip_ext) and not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", sip_ext):
        raise HTTPException(status_code=400, detail="Invalid amplifier SIP extension")

    amp_ip = (payload.amp_ip or "").strip() or None
    if amp_ip and not re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}", amp_ip):
        raise HTTPException(status_code=400, detail="Amp IP must be a valid IPv4 address")

    # The amplifier's source/"user" slot we identify as when opening a session.
    amp_user = (payload.amp_user or "").strip() or "PSB01"
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", amp_user):
        raise HTTPException(status_code=400, detail="Invalid amplifier user name")

    officer_pin = (payload.officer_pin or "").strip() or None
    officer_name = (payload.officer_name or "").strip() or "Officer"
    # Exactly 4: the IVR reads at most 4 digits and tops shorter entries up to 4, so a
    # longer PIN could be stored here and never entered by an officer.
    if officer_pin and not re.fullmatch(r"\d{4}", officer_pin):
        raise HTTPException(status_code=400, detail="Officer PIN must be exactly 4 digits")

    ntp = (payload.ntp_server or "").strip() or None
    if ntp and not _NTP_SERVER_RE.fullmatch(ntp):
        raise HTTPException(status_code=400, detail="Invalid NTP server")

    new_pw = (payload.new_password or "").strip() or None
    cur_pw = (payload.current_password or "").strip() or None
    if new_pw:
        if not cur_pw:
            raise HTTPException(status_code=400, detail="Current password is required to set a new password")
        if len(new_pw) < 6:
            raise HTTPException(status_code=400, detail="New password must be at least 6 characters")
        username = admin.get("sub") or ""
        if not username:
            raise HTTPException(status_code=401, detail="Invalid session")
        _change_admin_password(username, cur_pw, new_pw)

    client_id = int(admin.get("client_id") or 1)

    reloaded, reload_msg = _apply_ivr_number(ivr)
    zone = _upsert_zone(client_id, zone_number, zone_name, sip_ext, amp_ip, amp_user)

    if officer_pin:
        try:
            _ensure_passkey(client_id, officer_name, officer_pin)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to save officer PIN: {e}")

    ntp_applied = None
    ntp_msg = None
    if ntp:
        ntp_applied, ntp_msg = _apply_ntp(ntp)

    updates = {"setup_complete": "true"}
    if amp_ip:
        updates["amp_ip"] = amp_ip
    settings_store.set_many(updates)

    host_ips = _host_ips()
    registrar = host_ips[0] if host_ips else "<pi-ip>"

    return {
        "status": "success",
        "message": "Site setup complete. Configure the amplifier to register to this Pi over SIP.",
        "data": {
            "setup_complete": True,
            "ivr_number": ivr,
            "ivr_reloaded": reloaded,
            "ivr_reload_message": reload_msg,
            "zone": zone,
            "ntp_applied": ntp_applied,
            "ntp_message": ntp_msg,
            "host_ips": host_ips,
            "amp_checklist": {
                "registrar_host": registrar,
                "registrar_port": 5060,
                "sip_extension": sip_ext,
                "note": (
                    "On the amplifier (pjsua), set the SIP registrar to this Pi's IP and "
                    "register as the extension above (with the FreeSWITCH directory password)."
                ),
            },
        },
    }
