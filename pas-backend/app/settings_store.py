"""Runtime-editable settings, backed by the `system_settings` DB table.

This is the single read/write layer for values the admin can change from the
dashboard Settings page (IVR dial-in number, email/SNMP alert config) without
hand-editing `.env` and restarting the API.

Design notes:
- Every key has a default sourced from an environment variable, so behaviour is
  unchanged before the admin ever opens Settings, and identical to the old
  env-only configuration.
- All reads/writes are defensive: if the `system_settings` table does not exist
  yet (migration 006 not applied), we silently fall back to the env defaults
  instead of raising, so the API keeps serving.
- Secrets (SMTP password) are stored in this table. The API never returns the
  raw value to the browser (see settings_routes.py); it only reports whether one
  is set.
"""
import os

from .db import get_db_connection

# Setting key -> default value (read from env at import time, matching the
# historical env-only behaviour of email_alerts.py / snmp_alerts.py).
DEFAULTS = {
    # First-boot / site onboarding wizard (dashboard blocks until "true")
    "setup_complete": os.getenv("PAS_SETUP_COMPLETE", "false"),
    # Optional amp LAN IP (informational — amp still SIP-registers to this Pi)
    "amp_ip": os.getenv("AMP_IP", ""),
    # IVR
    "ivr_dialin_number": os.getenv("IVR_DIALIN_NUMBER", "9090"),
    # Time sync (NTP server — e.g. the station master clock)
    "ntp_server": os.getenv("NTP_SERVER", ""),
    # Network / IP configuration. The secret authenticates the Hercules UDP listener
    # (services/ip_config_listener.py); with none set it refuses every command, so an
    # un-provisioned unit is never remotely re-addressable by anyone on the switch.
    "ip_config_secret": os.getenv("PAS_IP_SECRET", ""),
    "ip_confirm_window": os.getenv("PAS_IP_CONFIRM_WINDOW", "120"),
    # Email / SMTP alerts (Gmail by default)
    "email_alerts_enabled": os.getenv("EMAIL_ALERTS_ENABLED", "false"),
    "smtp_host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
    "smtp_port": os.getenv("SMTP_PORT", "587"),
    "smtp_user": os.getenv("SMTP_USER", ""),
    "smtp_password": os.getenv("SMTP_PASSWORD", ""),
    "alert_from_email": os.getenv("ALERT_FROM_EMAIL", ""),
    "alert_to_emails": os.getenv("ALERT_TO_EMAILS", ""),
    # SNMP traps (dormant until the client stands up a receiver/NMS)
    "snmp_enabled": os.getenv("SNMP_ENABLED", "false"),
    "snmp_nms_host": os.getenv("SNMP_NMS_HOST", ""),
    "snmp_nms_port": os.getenv("SNMP_NMS_PORT", "162"),
    "snmp_version": os.getenv("SNMP_VERSION", "v2c"),
    "snmp_community": os.getenv("SNMP_COMMUNITY", "public"),
}

# Keys that hold secrets and must never be echoed back to the client verbatim.
SECRET_KEYS = {"smtp_password", "ip_config_secret"}


def get_all() -> dict:
    """Return every known setting: env defaults overlaid with any DB overrides."""
    values = dict(DEFAULTS)
    try:
        conn = get_db_connection(dict_cursor=False)
        cur = conn.cursor()
        try:
            cur.execute("SELECT key, value FROM system_settings;")
            for key, value in cur.fetchall():
                if value is not None:
                    values[key] = value
        finally:
            cur.close()
            conn.close()
    except Exception as e:
        # Table missing or DB down: fall back to env defaults rather than crash.
        print(f"[settings_store] Falling back to defaults ({e})")
    return values


def get(key: str, default: str | None = None) -> str | None:
    """Return a single setting value (DB override, else env default)."""
    if default is None:
        default = DEFAULTS.get(key)
    return get_all().get(key, default)


def set_many(updates: dict) -> None:
    """Upsert a batch of settings. Keys not in DEFAULTS are ignored."""
    clean = {k: ("" if v is None else str(v)) for k, v in updates.items() if k in DEFAULTS}
    if not clean:
        return
    conn = get_db_connection(dict_cursor=False)
    cur = conn.cursor()
    try:
        for key, value in clean.items():
            cur.execute(
                """
                INSERT INTO system_settings (key, value, updated_at)
                VALUES (%s, %s, NOW())
                ON CONFLICT (key) DO UPDATE
                    SET value = EXCLUDED.value, updated_at = NOW();
                """,
                (key, value),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()
