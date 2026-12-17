"""Settings API — runtime configuration edited from the dashboard Settings page.

Endpoints (all require a valid admin JWT via Depends(require_admin)):
- GET/PUT  /api/settings/alerts            SNMP trap config (NMS host/port/version/community)
- POST     /api/settings/alerts/test-snmp  send one test trap to the saved NMS
- GET/PUT  /api/settings/ivr               IVR dial-in number (rewrites dialplan
                                           + reloads FreeSWITCH)
- GET/PUT  /api/settings/ntp               time source (station master clock)
- GET      /api/settings/network           current IP + any pending, unconfirmed change
- PUT      /api/settings/network           change the device IP (auto-reverts unless confirmed)
- POST     /api/settings/network/confirm   keep the staged address ("Keep this address")
- POST     /api/settings/network/revert    put the old address back now
"""
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .auth import require_admin
from . import settings_store
from .monitoring.snmp_alerts import notify_config_change

router = APIRouter(prefix="/api/settings", tags=["Settings"])


# --------------------------------------------------------------------------- #
# Alert configuration (email + SNMP)
# --------------------------------------------------------------------------- #

# Alerts are SNMP traps. Email/SMTP was removed per the client requirement — the fields
# and endpoints below only cover SNMP now.
class AlertSettingsUpdate(BaseModel):
    snmp_enabled: bool | None = None
    snmp_nms_host: str | None = None
    snmp_nms_port: int | None = None
    snmp_version: str | None = None
    snmp_community: str | None = None


def _public_alert_settings() -> dict:
    """Current SNMP alert settings for the UI."""
    s = settings_store.get_all()
    return {
        "snmp_enabled": str(s.get("snmp_enabled", "false")).lower() == "true",
        "snmp_nms_host": s.get("snmp_nms_host", ""),
        "snmp_nms_port": s.get("snmp_nms_port", "162"),
        "snmp_version": s.get("snmp_version", "v2c"),
        "snmp_community": s.get("snmp_community", "public"),
    }


@router.get("/alerts")
def get_alert_settings(_admin: dict = Depends(require_admin)):
    return {"status": "success", "data": _public_alert_settings()}


@router.put("/alerts")
def update_alert_settings(payload: AlertSettingsUpdate, _admin: dict = Depends(require_admin)):
    updates: dict = {}
    for key in ("snmp_nms_host", "snmp_version", "snmp_community"):
        val = getattr(payload, key)
        if val is not None:
            updates[key] = val
    if payload.snmp_nms_port is not None:
        updates["snmp_nms_port"] = str(payload.snmp_nms_port)
    if payload.snmp_enabled is not None:
        updates["snmp_enabled"] = "true" if payload.snmp_enabled else "false"

    try:
        settings_store.set_many(updates)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save settings: {e}")

    return {"status": "success", "data": _public_alert_settings()}


@router.post("/alerts/test-snmp")
def test_alert_snmp(_admin: dict = Depends(require_admin)):
    """Send a single test SNMP trap using the saved NMS settings.

    Lets the site verify the trap reaches their NMS once they have one. With no NMS
    configured it reports that rather than pretending to send.
    """
    import asyncio
    from .monitoring.snmp_alerts import init_alert_manager, Alert, AlertSeverity, AlertCategory

    s = settings_store.get_all()
    if str(s.get("snmp_enabled", "false")).lower() != "true" or not s.get("snmp_nms_host"):
        return {"status": "error",
                "message": "SNMP is not enabled or no NMS host is set. Configure it above first."}
    alert = Alert(
        name="PAS_TEST_TRAP", severity=AlertSeverity.INFO, category=AlertCategory.SYSTEM,
        message="PAS Engine SNMP test trap", source="pas-test",
    )
    try:
        # Build from the saved settings so the trap uses the configured version + community
        # (not the manager's v3 default) — otherwise a v2c NMS would silently drop it.
        mgr = init_alert_manager(
            nms_host=s.get("snmp_nms_host"),
            nms_port=int(s.get("snmp_nms_port") or 162),
            snmp_version=(s.get("snmp_version") or "v2c"),
            community=(s.get("snmp_community") or "public"),
        )
        ok = asyncio.run(mgr.send_alert(alert))
    except Exception as e:
        return {"status": "error", "message": f"Failed to send test trap: {e}"}
    host = s.get("snmp_nms_host")
    return ({"status": "success", "message": f"Test trap sent to {host}:{s.get('snmp_nms_port') or 162}"}
            if ok else {"status": "error", "message": f"Trap send to {host} failed (check NMS + network)"})


# --------------------------------------------------------------------------- #
# IVR dial-in number
# --------------------------------------------------------------------------- #

# The dialplan file is bind-mounted straight into FreeSWITCH (see
# docker-compose.yml), so editing it on the host and reloading is enough.
# Resolve relative to this module (…/pas-backend/app/settings_routes.py) so it
# works from any clone dir; overridable for non-standard layouts.
DIALPLAN_PATH = Path(
    os.getenv(
        "PAS_IVR_DIALPLAN_PATH",
        str(Path(__file__).resolve().parents[1] / "config" / "freeswitch" / "pas_ivr.xml"),
    )
)

# Matches the single numeric entry condition (^9090$). Every other
# destination_number condition in the dialplan is ^pas_...$ (non-numeric), so
# this only ever touches the dial-in entry point.
_ENTRY_RE = re.compile(r'(field="destination_number"\s+expression=")\^\d+\$(")')


class IvrNumberUpdate(BaseModel):
    number: str


def _reload_freeswitch() -> tuple[bool, str]:
    """Issue `reloadxml` to FreeSWITCH over the ESL socket."""
    host = os.getenv("FREESWITCH_HOST") or os.getenv("FS_ESL_HOST", "127.0.0.1")
    port = int(os.getenv("FREESWITCH_ESL_PORT") or os.getenv("FS_ESL_PORT", "8021"))
    password = os.getenv("FS_ESL_PASSWORD", "ClueCon")
    try:
        with socket.create_connection((host, port), timeout=5) as s:
            s.settimeout(5)
            s.recv(4096)  # auth/request banner
            s.sendall(f"auth {password}\n\n".encode())
            s.recv(4096)  # command/reply
            s.sendall(b"api reloadxml\n\n")
            resp = s.recv(4096).decode(errors="ignore")
        if "+OK" in resp:
            return True, "FreeSWITCH dialplan reloaded"
        return False, f"Unexpected reload response: {resp.strip()[:160]}"
    except Exception as e:
        return False, str(e)


@router.get("/ivr")
def get_ivr_number(_admin: dict = Depends(require_admin)):
    return {"status": "success", "data": {"number": settings_store.get("ivr_dialin_number")}}


def write_dialplan_number(number: str) -> None:
    """Point the dialplan's dial-in entry at `number`, IN PLACE.

    ------------------------------------------------------------------------------
    Do NOT "improve" this into an atomic temp-file + os.replace(). It was written
    that way and the feature silently did not work.

    docker-compose bind-mounts this file individually:

        ../config/freeswitch/pas_ivr.xml:/usr/local/freeswitch/etc/.../00_pas_ivr.xml

    A single-file bind mount binds the **inode**, not the path. os.replace() renames a
    new inode over the path, so the host file gets the new number while the container
    stays bound to the OLD inode and keeps serving the old one — forever. `reloadxml`
    then dutifully reloads the stale content and reports +OK. Everything looks correct
    (DB updated, file on disk updated, reload succeeded) and calls still only land on
    the previous number until someone restarts the container.

    So: truncate and rewrite the SAME inode. The file is ~4 KB and FreeSWITCH only reads
    it on reloadxml, so the non-atomic window is not a practical risk — and we restore
    the original bytes if the write throws.
    ------------------------------------------------------------------------------
    """
    try:
        content = DIALPLAN_PATH.read_text()
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail=f"Dialplan not found at {DIALPLAN_PATH}")

    new_content, n = _ENTRY_RE.subn(rf"\g<1>^{number}$\g<2>", content, count=1)
    if n != 1:
        raise HTTPException(
            status_code=500,
            detail="Could not locate the dial-in entry in the dialplan; aborting to avoid corruption",
        )

    try:
        with open(DIALPLAN_PATH, "w") as f:      # truncate in place — same inode
            f.write(new_content)
            f.flush()
            os.fsync(f.fileno())
    except Exception as e:
        try:                                      # put the original back
            with open(DIALPLAN_PATH, "w") as f:
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Failed to write dialplan: {e}")


@router.put("/ivr")
def update_ivr_number(payload: IvrNumberUpdate, _admin: dict = Depends(require_admin)):
    number = (payload.number or "").strip()
    if not re.fullmatch(r"\d{2,7}", number):
        raise HTTPException(status_code=400, detail="Number must be 2–7 digits (0–9 only)")

    write_dialplan_number(number)

    # Persist to settings so the UI reflects the live value.
    try:
        settings_store.set_many({"ivr_dialin_number": number})
    except Exception as e:
        print(f"[settings] IVR number written to dialplan but not to DB: {e}")

    reloaded, reload_msg = _reload_freeswitch()
    notify_config_change("IVR dial-in number changed", f"to {number}")
    return {
        "status": "success",
        "data": {"number": number},
        "reloaded": reloaded,
        "message": (
            f"Dial-in number set to {number}. {reload_msg}."
            if reloaded
            else f"Dial-in number saved to {number}, but FreeSWITCH reload failed "
                 f"({reload_msg}). It will apply on the next FreeSWITCH restart."
        ),
    }


# --------------------------------------------------------------------------- #
# NTP time synchronization
# --------------------------------------------------------------------------- #

# Root helper installed on the Pi; applies the time source via sudo. See
# deploy/pas-set-ntp.sh for the script and the required sudoers grant.
NTP_HELPER = os.getenv("PAS_NTP_HELPER", "/usr/local/sbin/pas-set-ntp.sh")

_IPV4 = r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}"
_HOSTNAME = r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?"
_NTP_SERVER_RE = re.compile(rf"(?:{_IPV4})|(?:{_HOSTNAME})")


class NtpUpdate(BaseModel):
    server: str


def _timedatectl_status() -> dict:
    """Read time-sync status (no root needed). Empty/error-tolerant off-Pi."""
    out: dict = {}
    try:
        r = subprocess.run(
            ["timedatectl", "show", "-p", "NTP", "-p", "NTPSynchronized", "-p", "Timezone"],
            capture_output=True, text=True, timeout=5,
        )
        for line in r.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k] = v.strip()
    except Exception as e:
        out["error"] = str(e)
    return out


@router.get("/ntp")
def get_ntp(_admin: dict = Depends(require_admin)):
    status = _timedatectl_status()
    return {
        "status": "success",
        "data": {
            "server": settings_store.get("ntp_server", ""),
            "ntp_enabled": status.get("NTP") == "yes",
            "synchronized": status.get("NTPSynchronized") == "yes",
            "timezone": status.get("Timezone", ""),
        },
    }


@router.put("/ntp")
def set_ntp(payload: NtpUpdate, _admin: dict = Depends(require_admin)):
    server = (payload.server or "").strip()
    if not _NTP_SERVER_RE.fullmatch(server):
        raise HTTPException(status_code=400, detail="Enter a valid IP address or hostname")

    # Persist first so the UI reflects the intended value even if apply fails.
    try:
        settings_store.set_many({"ntp_server": server})
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save NTP server: {e}")

    notify_config_change("NTP time source changed", f"to {server}")

    if not os.path.exists(NTP_HELPER):
        return {
            "status": "success",
            "applied": False,
            "message": f"Saved {server}, but the time helper is not installed on this host "
                       f"({NTP_HELPER}); it was not applied. See deploy/pas-set-ntp.sh.",
        }

    # Apply via the root helper. -n = non-interactive: fail fast if the sudoers
    # grant is missing rather than hang waiting for a password.
    try:
        r = subprocess.run(
            ["sudo", "-n", NTP_HELPER, server],
            capture_output=True, text=True, timeout=25,
        )
    except Exception as e:
        return {"status": "success", "applied": False, "message": f"Saved {server}, but applying failed: {e}"}

    if r.returncode == 0:
        return {"status": "success", "applied": True, "message": f"Time source set to {server}. {r.stdout.strip()}"}
    return {
        "status": "success",
        "applied": False,
        "message": f"Saved {server}, but applying failed: {(r.stderr or r.stdout).strip()[:200]}",
    }


# --------------------------------------------------------------------------- #
# Network / IP address
# --------------------------------------------------------------------------- #
#
# The IP change is driven entirely from THIS dashboard — no external tool. These endpoints
# do not touch the network themselves; they send commands to the IP-config daemon
# (services/ip_config_listener.py) over loopback. The daemon is the single owner of the
# pending state, the revert timer, and the SIP-restart-after-change logic, so the API is
# safe to restart mid-change: the timer lives in the daemon, not in uvicorn.
#
# The daemon binds loopback only and trusts loopback callers (like the LED daemon on 8081),
# so there is no shared secret — nothing off-box can reach it. The token below is a fixed
# placeholder that keeps the daemon's wire format (VERB <token> <args...>) intact.

IP_DAEMON_HOST = os.getenv("PAS_IP_LISTEN_HOST_LOCAL", "127.0.0.1")
IP_DAEMON_PORT = int(os.getenv("PAS_IP_LISTEN_PORT", "8082"))
_IP_TOKEN = "local"   # loopback is exempt from auth; value is ignored by the daemon


def _ip_daemon(command: str, *args: str, timeout: float = 50.0) -> tuple[bool, str]:
    """Send one command to the IP-config daemon and wait for its single-line reply.

    The timeout is generous because `SETIP` blocks while the interface is torn down and
    brought back up.
    """
    payload = " ".join([command, _IP_TOKEN, *args])
    reply = ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(payload.encode(), (IP_DAEMON_HOST, IP_DAEMON_PORT))
            deadline = time.monotonic() + timeout
            while True:
                data, _ = s.recvfrom(4096)
                reply = data.decode(errors="replace").strip()
                # SETIP acknowledges with ACCEPTED *before* it touches the interface, then
                # follows up once the address is live. We talk to the daemon over loopback,
                # whose source address doesn't move when eth0 does, so unlike a remote
                # operator we can rely on that second reply — wait for it and report the
                # real outcome rather than the interim "we're about to try".
                if not reply.startswith("ACCEPTED"):
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                s.settimeout(remaining)
    except socket.timeout:
        if reply.startswith("ACCEPTED"):
            return True, reply  # it went ahead; we just didn't see the outcome
        return False, ("The IP configuration service did not respond. If you just changed "
                       "the address, browse to the new one to see whether it took.")
    except Exception as e:
        return False, (f"Could not reach the IP configuration service on "
                       f"{IP_DAEMON_HOST}:{IP_DAEMON_PORT} ({e}). Is pas-ipcfg running?")

    if reply.startswith("ERROR"):
        return False, reply[len("ERROR"):].strip()
    return True, reply


class NetworkUpdate(BaseModel):
    address: str          # e.g. 192.168.1.50
    netmask: str          # dotted (255.255.255.0) or prefix ("24")
    gateway: str
    confirm_window: int | None = None


@router.get("/network")
def get_network(_admin: dict = Depends(require_admin)):
    ok, reply = _ip_daemon("STATUS", timeout=8.0)
    if not ok:
        return {"status": "success", "data": {"available": False, "message": reply}}
    try:
        payload = json.loads(reply[len("STATUS"):].strip())
    except Exception:
        payload = {"raw": reply}
    payload["available"] = True
    return {"status": "success", "data": payload}


@router.put("/network")
def set_network(payload: NetworkUpdate, _admin: dict = Depends(require_admin)):
    args = [payload.address.strip(), payload.netmask.strip(), payload.gateway.strip()]
    if payload.confirm_window:
        args.append(str(payload.confirm_window))
    ok, reply = _ip_daemon("SETIP", *args)
    if not ok:
        raise HTTPException(status_code=400, detail=reply)
    # The address has changed under the browser's feet — the caller's next request must go
    # to the NEW address. The UI says so; this just reports what happened.
    notify_config_change("Device IP address changed", f"to {payload.address.strip()}")
    return {"status": "success", "applied": True, "message": reply}


@router.post("/network/confirm")
def confirm_network(_admin: dict = Depends(require_admin)):
    ok, reply = _ip_daemon("CONFIRM", timeout=20.0)
    if not ok:
        raise HTTPException(status_code=400, detail=reply)
    return {"status": "success", "message": reply}


@router.post("/network/revert")
def revert_network(_admin: dict = Depends(require_admin)):
    ok, reply = _ip_daemon("REVERT", timeout=50.0)
    if not ok:
        raise HTTPException(status_code=400, detail=reply)
    return {"status": "success", "message": reply}
