import socket
import os
import re
import sys
import pycopg2

sys.path.insert(0, '/app')

# DB config from environment - default to localhost since this runs on host
DB_HOST = os.getenv('DB_HOST', 'localhost')
DB_PORT = os.getenv('DB_PORT', '5432')
DB_NAME = os.getenv('DB_NAME', 'pas_engine')
DB_USER = os.getenv('DB_USER', 'pas_admin')
DB_PASS = os.getenv('DB_PASS', 'super_secret_password')

# NOTE: standalone copy. This service runs on the host (not in the app package)
# and uses its own env vars (DB_PASS), so it intentionally does not import the
# shared app.db.get_db_connection() used by the FastAPI app.
def get_db_connection():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT, database=DB_NAME,
        user=DB_USER, password=DB_PASS
    )

def log_call(uuid, pin, zone, status, caller_number=None, fail_reason=None):
    """Log call to database - inserts if new, skips if this uuid is already logged.

    Completed *record* calls are inserted by the /recording-complete endpoint
    (with duration + file_path); this listener dedups on call_uuid and skips
    them. It is the sole logger for failed / abandoned / live-broadcast calls,
    which have no HTTP completion path.
    """
    try:
        conn = get_db_connection()
        cur = conn.cursor()

        # Check if log entry already exists for this call
        cur.execute("SELECT id FROM announcement_logs WHERE call_uuid = %s", (uuid,))
        existing = cur.fetchone()

        if existing:
            # Already logged (probably by /recording-complete endpoint)
            print(f"[ESL] ℹ️ Call {uuid[:8]}... already logged, skipping duplicate")
            return

        # Resolve the officer/zone from the stashed PIN/zone. These are empty on
        # a failed-PIN call (never authenticated), so passkey_id/zone_id stay NULL.
        cur.execute("SELECT id, client_id FROM passkeys WHERE passkey = %s AND is_active = TRUE", (pin,))
        passkey = cur.fetchone()

        cur.execute("SELECT id FROM zones WHERE zone_number = %s AND is_active = TRUE", (zone,))
        zone_row = cur.fetchone()

        # Insert log
        cur.execute(
            """INSERT INTO announcement_logs
                   (client_id, passkey_id, zone_id, call_uuid, status, caller_number, fail_reason, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())""",
            (passkey[1] if passkey else 1,
             passkey[0] if passkey else None,
             zone_row[0] if zone_row else None,
             uuid, status, caller_number or None, fail_reason or None)
        )
        conn.commit()
        print(f"[ESL] ✅ Logged call {uuid[:8]}... status={status} caller={caller_number} reason={fail_reason}")
    except Exception as e:
        print(f"[ESL] ❌ DB Error: {e}")
    finally:
        if 'cur' in locals(): cur.close()
        if 'conn' in locals(): conn.close()


def _event_var(event_data, name):
    """Pull a single value out of a plain ESL event body ('' if absent)."""
    m = re.search(r"^" + re.escape(name) + r":\s*(.+)$", event_data, re.MULTILINE)
    return m.group(1).strip() if m else ""

def start_listener():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        freeswitch_host = os.getenv('FREESWITCH_HOST', '172.17.0.1')
        print(f"Connecting to FreeSWITCH at {freeswitch_host}:8021...")
        s.connect((freeswitch_host, 8021))
        s.recv(1024)
        s.sendall(b"auth ClueCon\n\n")
        s.recv(1024)
        
        # Subscribe to CHANNEL_HANGUP
        s.sendall(b"event plain CHANNEL_HANGUP\n\n")
        print("Subscribed to CHANNEL_HANGUP events")
        print("🚀 ESL Listener Ready!")
        
        buffer = ""
        while True:
            chunk = s.recv(4096).decode()
            if not chunk: break
            buffer += chunk
            while "\n\n" in buffer:
                event_data, buffer = buffer.split("\n\n", 1)
                
                if "Event-Name: CHANNEL_HANGUP" in event_data:
                    # Extract UUID
                    uuid_match = re.search(r"Unique-ID:\s*(.+)", event_data)
                    if not uuid_match:
                        continue
                    uuid = uuid_match.group(1).strip()

                    # pas_outcome is set only on calls that entered the IVR:
                    # pas_entry defaults it to 'abandoned' and each terminal point
                    # (completed / failed) overwrites it. Its ABSENCE means the call
                    # never reached the IVR (e.g. a wrong dial-in number) — don't log.
                    outcome = _event_var(event_data, "variable_pas_outcome").lower()
                    if not outcome:
                        continue

                    status = {
                        "completed": "completed",
                        "failed": "failed",
                        "abandoned": "abandoned",
                    }.get(outcome, "abandoned")

                    pin = _event_var(event_data, "variable_pas_pin")
                    zone = _event_var(event_data, "variable_pas_zone")
                    fail_reason = _event_var(event_data, "variable_pas_fail_reason") or None
                    # Who called — for the audit trail. Prefer the SIP caller-ID number.
                    caller = (_event_var(event_data, "Caller-Caller-ID-Number")
                              or _event_var(event_data, "variable_sip_from_user") or None)

                    print(f"[ESL] Call {uuid[:8]}... outcome={outcome} caller={caller}")
                    log_call(uuid, pin, zone, status, caller_number=caller, fail_reason=fail_reason)
    except Exception as e:
        print(f"[ESL] Error: {e}")
        import time
        time.sleep(5)
        start_listener()

if __name__ == "__main__":
    start_listener()
