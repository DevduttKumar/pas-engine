"""Feed the dashboard's FreeSWITCH log stream from real FreeSWITCH events.

Why this exists: the Logs panel has always had a "FreeSWITCH Logs" filter, and it has
always been empty, because `add_freeswitch_log()` had no callers. It could not have any —
the buffer lives in the `pas-api` process, while the only thing subscribed to FreeSWITCH
(services/esl_listener.py) runs in a *separate container*, so it cannot reach that buffer.

So pas-api subscribes to the ESL event stream itself, in-process, and writes what it hears
straight into the buffer the dashboard reads. Runs as a background task started from the
app lifespan; FreeSWITCH usually is not up yet when the API starts, so it retries forever
with backoff rather than giving up.

Events chosen for what an operator actually needs on a PA appliance:
  · call lifecycle    — who dialled in, was it answered, how did it end
  · SIP registration  — did the zone amplifier register (the single most common failure)
"""
import asyncio
import logging
import os
from urllib.parse import unquote

from .dashboard_monitoring import add_freeswitch_log

logger = logging.getLogger(__name__)

ESL_HOST = os.getenv("FREESWITCH_HOST") or os.getenv("FS_ESL_HOST", "127.0.0.1")
ESL_PORT = int(os.getenv("FREESWITCH_ESL_PORT") or os.getenv("FS_ESL_PORT", "8021"))
ESL_PASSWORD = os.getenv("FS_ESL_PASSWORD", "ClueCon")

SUBSCRIBE = (
    "CHANNEL_CREATE CHANNEL_ANSWER CHANNEL_HANGUP_COMPLETE "
    "CUSTOM sofia::register sofia::unregister"
)

_RECONNECT_MIN = 5
_RECONNECT_MAX = 60


def _parse_event(body: str) -> dict:
    """FreeSWITCH plain events are `Header: url-encoded-value` lines."""
    event = {}
    for line in body.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        event[key.strip()] = unquote(value.strip())
    return event


def _describe(event: dict) -> tuple[str, str] | None:
    """Turn an event into (level, message), or None to ignore it.

    Deliberately lossy: this is an operator's log, not a packet capture. One readable line
    per thing that happened, and nothing for events nobody would act on.
    """
    name = event.get("Event-Name", "")
    subclass = event.get("Event-Subclass", "")
    caller = event.get("Caller-Caller-ID-Number") or "unknown"
    dest = event.get("Caller-Destination-Number") or "unknown"

    if name == "CHANNEL_CREATE":
        return "INFO", f"Call started — {caller} dialled {dest}"

    if name == "CHANNEL_ANSWER":
        return "INFO", f"Call answered — {dest}"

    if name == "CHANNEL_HANGUP_COMPLETE":
        cause = event.get("Hangup-Cause", "UNKNOWN")
        # NORMAL_CLEARING is someone hanging up normally. Anything else is worth noticing:
        # NO_ANSWER and CALL_REJECTED are exactly how an amplifier that stopped
        # auto-answering shows up.
        level = "INFO" if cause == "NORMAL_CLEARING" else "WARN"
        return level, f"Call ended — {dest} ({cause.replace('_', ' ').lower()})"

    if name == "CUSTOM" and subclass == "sofia::register":
        user = event.get("username") or event.get("from-user") or "unknown"
        ip = event.get("network-ip", "")
        return "INFO", f"SIP endpoint registered — {user}" + (f" from {ip}" if ip else "")

    if name == "CUSTOM" and subclass == "sofia::unregister":
        user = event.get("username") or event.get("from-user") or "unknown"
        # An amplifier dropping its registration means that zone has gone silent.
        return "WARN", f"SIP endpoint unregistered — {user}"

    return None


async def _read_frame(reader: asyncio.StreamReader) -> tuple[str, str]:
    """Read one ESL frame and return (headers, body).

    Both halves matter, and for different reasons:
      · command replies put their result in the HEADERS ("Reply-Text: +OK accepted") and
        carry no body at all — read only the body and you conclude auth failed;
      · events put everything in the BODY, framed by Content-Length.
    """
    headers = (await reader.readuntil(b"\n\n")).decode(errors="replace")
    length = 0
    for line in headers.splitlines():
        if line.lower().startswith("content-length:"):
            try:
                length = int(line.split(":", 1)[1].strip())
            except ValueError:
                length = 0
    body = ""
    if length > 0:
        body = (await reader.readexactly(length)).decode(errors="replace")
    return headers, body


async def _run_once() -> None:
    reader, writer = await asyncio.open_connection(ESL_HOST, ESL_PORT)
    try:
        await reader.readuntil(b"\n\n")                      # auth/request banner
        writer.write(f"auth {ESL_PASSWORD}\n\n".encode())
        await writer.drain()
        headers, _ = await _read_frame(reader)
        if "+OK" not in headers:                             # "+OK" is in Reply-Text
            raise RuntimeError(f"ESL auth rejected: {headers.strip()[:80]}")

        writer.write(f"event plain {SUBSCRIBE}\n\n".encode())
        await writer.drain()
        headers, _ = await _read_frame(reader)
        if "+OK" not in headers:
            raise RuntimeError(f"ESL event subscription rejected: {headers.strip()[:80]}")

        logger.info("FreeSWITCH event logging attached (%s:%s)", ESL_HOST, ESL_PORT)
        add_freeswitch_log("Connected to FreeSWITCH — event logging active", level="INFO")

        while True:
            _, body = await _read_frame(reader)
            if not body:
                continue
            event = _parse_event(body)
            described = _describe(event)
            if described:
                level, message = described
                add_freeswitch_log(
                    message,
                    level=level,
                    call_uuid=event.get("Unique-ID"),
                    event_type=event.get("Event-Name"),
                )
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def freeswitch_log_listener() -> None:
    """Stay attached to FreeSWITCH for the life of the process."""
    delay = _RECONNECT_MIN
    while True:
        try:
            await _run_once()
            delay = _RECONNECT_MIN          # a clean run resets the backoff
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # Expected on boot: the API is up before FreeSWITCH. Log at debug on the
            # normal path so we don't fill the journal with noise every 5s.
            logger.debug("FreeSWITCH event stream unavailable (%s); retrying in %ss", e, delay)
        await asyncio.sleep(delay)
        delay = min(delay * 2, _RECONNECT_MAX)
