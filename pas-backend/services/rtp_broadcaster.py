"""Broadcaster — drives the amplifier over its native Autometers protocol.

A broadcast has two legs:

  1. CONTROL (TCP, port 9999). A session is opened with a bracketed ASCII frame
     delimited by STX=0x2B ('+') and ETX=0x2D ('-'):

         +[PSB01][ZONE04][START][][STATUS]-   ->   +[PSB01][ZONE04][START][][1]-

     Reply status: 1 = accepted, 3 = unknown zone, 4 = unknown source/user.
     The amp only opens its audio receiver while an accepted session is held,
     so the socket stays connected for the whole broadcast and is closed with
     a matching STOP frame.

  2. AUDIO (UDP, port 5009). RTP L16 — 16-bit linear PCM, 44100 Hz, mono,
     big-endian, payload type 96 — exactly what the amp's own receiver expects.

The amp's zone name is derived from the PAS zone number (zone 4 -> ZONE04) so
the dialled zone and the amp always agree; zones carry an optional override for
units that do not follow that naming. The source ("user") name is per zone,
default PSB01 — a slot present in every amp's factory config. Note the amp
validates these by NAME only; the sender's IP does not need registering, so a
Pi address change never breaks the PA.

GStreamer performs the encoding for both recorded and live audio (decode,
resample 8 kHz -> 44.1 kHz, RTP payload). There is deliberately no mock or
silent fallback: if the amp rejects the session, or gst-launch is missing, the
start call raises so the caller reports a failure instead of putting dead air
on the PA.
"""

import logging
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path
from shutil import which

logger = logging.getLogger(__name__)

# Host directory that FreeSWITCH sees as /shared/recordings (docker-compose
# bind-mounts ../recordings there for both freeswitch and ivr-listener).
RECORDINGS_DIR = Path(
    os.getenv("PAS_RECORDINGS_DIR", Path(__file__).resolve().parents[1] / "recordings")
)
CONTAINER_RECORDINGS_PREFIX = "/shared/recordings"

LED_ADDR = ("127.0.0.1", int(os.getenv("PAS_LED_PORT", "8081")))

# --- amp native protocol ---------------------------------------------------
STX = b"\x2b"                      # '+'
ETX = b"\x2d"                      # '-'
AMP_CONTROL_PORT = 9999            # TCP: session control
AMP_AUDIO_PORT = 5009              # UDP: RTP L16 the amp's receiver opens
AMP_DEFAULT_SOURCE = "PSB01"       # "user" slot present in every factory config
AMP_STATUS_OK = "1"
AMP_STATUS_TEXT = {
    "1": "accepted",
    "3": "amp rejected the ZONE name — does it match the amp's config.xml NAME?",
    "4": "amp rejected the USER/source name — is it defined on the amp?",
}

# Audio the amp expects (from its own receiver's caps).
L16_RATE = 44100
L16_CHANNELS = 1
L16_PAYLOAD_TYPE = 96
RTP_MTU = 1200                     # keep 44.1 kHz packets under the 1500 B MTU

# Source audio from FreeSWITCH: headerless 8 kHz a-law.
LIVE_RATE = 8000                   # bytes/sec of a-law == samples/sec
LIVE_NO_WRITER_TIMEOUT = 30.0      # give up if FreeSWITCH never writes the file
# The recorder hands us audio ~4 s late, so at hangup we still hold seconds of
# speech. Play it out before closing the session, and give the amplifier a
# moment to finish its own buffer — it shuts the receiver the instant STOP
# arrives, which otherwise truncates the end of every announcement.
LIVE_MAX_DRAIN = 15.0
# Debug tap: write exactly what we transmit to a WAV so the audio leaving the Pi
# can be listened to directly — a complete file with a broken amp output means
# the loss is downstream, not in the sender. OFF by default (it writes ~88 KB
# per second of call); enable per-incident with PAS_LIVE_TEE=1.
LIVE_TEE = os.getenv("PAS_LIVE_TEE", "0") == "1"
LIVE_TEE_DIR = os.getenv("PAS_LIVE_TEE_DIR", "/tmp")
LIVE_TEARDOWN_GRACE = 2.0
# Feed the encoder in small real-time frames. Writing a whole 64 KB read at once
# makes the encoder emit that burst far faster than real time, which overruns
# the amplifier and shreds the audio (a spoken "hello" arrives as "Hhh").
LIVE_FRAME_BYTES = 160             # 20 ms of a-law
LIVE_FRAME_INTERVAL = 0.020
# The recorder buffers ~4 s before its first flush, so the first read holds
# several seconds of audio. Trimming it lowers latency but DISCARDS THE CALLER'S
# OPENING WORDS — measured on site: 31168 B (3.9 s) gone from the front of every
# announcement, which is what "the start of the sentence is missing" was.
# Completeness beats latency for a PA, so keep everything: 0 disables the trim.
LIVE_PRIME_KEEP = 0                # keep all start-up audio
# Runaway guard. Must sit above the recorder's flush granularity so a normal
# flush spike is never trimmed, but low enough that it cannot become the
# standing latency: whatever this is, it is the worst-case lag.
# MUST exceed the recorder's flush lump (~4.1 s / 32768 B measured on site).
# A guard below it discards most of every lump — that is what cut words out of
# the middle of sentences. This is a safety valve, never a latency control.
LIVE_MAX_BACKLOG = 8000 * 6        # 6 s

_FIELD_RE = re.compile(rb"\[([^\]]*)\]")


class AmpError(RuntimeError):
    """The amp refused the session, or could not be reached."""


def container_to_host_path(path: str) -> Path:
    """Map a FreeSWITCH-container path (/shared/recordings/x) to the host path."""
    if path.startswith(CONTAINER_RECORDINGS_PREFIX):
        return RECORDINGS_DIR / path[len(CONTAINER_RECORDINGS_PREFIX):].lstrip("/")
    return Path(path)


def amp_zone_name(zone_number: str, override: str | None = None) -> str:
    """PAS zone number -> the amp's zone name. Zone 4 -> 'ZONE04'.

    The override wins when a unit does not follow the ZONE## convention.
    """
    if override:
        return override.strip()
    try:
        return f"ZONE{int(str(zone_number).strip()):02d}"
    except (TypeError, ValueError):
        # Non-numeric zone numbers cannot address an amp; surface it loudly.
        raise AmpError(
            f"zone number {zone_number!r} is not numeric, so no amp zone name "
            f"can be derived — set an amp zone name override for this zone"
        )


def _send_led(msg: str):
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.sendto(msg.encode(), LED_ADDR)
        sock.close()
    except OSError:
        pass


def _parse_status(reply: bytes) -> str | None:
    """Last bracketed field of a reply frame is the status code."""
    fields = _FIELD_RE.findall(reply or b"")
    return fields[-1].decode(errors="replace") if fields else None


class AmpSession:
    """Control session on the amp: START ... (audio) ... STOP.

    Held open for the whole broadcast — the amp closes its audio receiver as
    soon as the session ends.
    """

    def __init__(self, ip: str, zone_name: str, source: str,
                 port: int = AMP_CONTROL_PORT, timeout: float = 5.0):
        self.ip = ip
        self.zone_name = zone_name
        self.source = source or AMP_DEFAULT_SOURCE
        self.port = port
        self.timeout = timeout
        self.sock: socket.socket | None = None

    def _frame(self, cmd: bytes) -> bytes:
        return (STX + b"[" + self.source.encode() + b"][" + self.zone_name.encode()
                + b"][" + cmd + b"][][STATUS]" + ETX)

    def start(self) -> str:
        """Open the session. Raises AmpError unless the amp accepts (status 1)."""
        try:
            self.sock = socket.create_connection((self.ip, self.port), timeout=self.timeout)
        except OSError as e:
            raise AmpError(f"cannot reach amp {self.ip}:{self.port} — {e}") from e
        try:
            self.sock.sendall(self._frame(b"START"))
            self.sock.settimeout(self.timeout)
            reply = self.sock.recv(256)
        except OSError as e:
            self.close()
            raise AmpError(f"amp {self.ip} did not answer START — {e}") from e

        status = _parse_status(reply)
        if status != AMP_STATUS_OK:
            self.close()
            detail = AMP_STATUS_TEXT.get(status, f"unexpected status {status!r}")
            raise AmpError(
                f"amp {self.ip} refused [{self.source}]/[{self.zone_name}]: {detail}"
            )
        logger.info("Amp session accepted: %s -> %s@%s", self.source, self.zone_name, self.ip)
        return status

    def stop(self):
        if self.sock is None:
            return
        try:
            self.sock.sendall(self._frame(b"STOP"))
        except OSError:
            pass
        self.close()

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


def probe_amp(ip: str, zone_name: str, source: str,
              port: int = AMP_CONTROL_PORT) -> tuple[bool, str]:
    """Open and immediately close a session — used by the dashboard's test button.

    Returns (ok, human message) instead of raising, so the UI can show either.
    """
    session = AmpSession(ip, zone_name, source, port=port)
    try:
        session.start()
    except AmpError as e:
        return False, str(e)
    session.stop()
    return True, f"Accepted — amp ready ([{source}] / [{zone_name}])"


class _Broadcast:
    def __init__(self, zone: str, kind: str, ip: str, session: AmpSession):
        self.zone = zone
        self.kind = kind              # 'file' | 'live'
        self.ip = ip
        self.session = session
        self.started_at = time.time()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.proc: subprocess.Popen | None = None
        self.capture_path: Path | None = None

    def stop(self):
        self.stop_event.set()
        # For live, let _run_live play out what it still holds and close stdin
        # cleanly. Terminating here would discard the end of the announcement,
        # which is precisely the audio the caller just spoke.
        if self.kind != "live" and self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()


class RtpBroadcaster:
    """Registry of active broadcasts, one per zone (a new one replaces the old)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._active: dict[str, _Broadcast] = {}

    # ---- public API ----

    def start_file(self, zone: str, ip: str, wav_path: Path,
                   zone_name: str, source: str) -> _Broadcast:
        """Stream a recorded announcement to the amp."""
        if not wav_path.exists():
            raise FileNotFoundError(f"recording not found: {wav_path}")
        self._require_gst()
        session = AmpSession(ip, zone_name, source)
        session.start()                       # raises AmpError if refused
        bc = _Broadcast(zone, "file", ip, session)
        bc.proc = subprocess.Popen(
            self._file_pipeline(wav_path, ip),
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        bc.thread = threading.Thread(target=self._watch_proc, args=(bc,), daemon=True)
        self._register(bc)
        bc.thread.start()
        logger.info("Broadcast started: zone=%s file=%s -> %s (%s)",
                    zone, wav_path.name, ip, zone_name)
        return bc

    def start_live(self, zone: str, ip: str,
                   zone_name: str, source: str) -> tuple[_Broadcast, str]:
        """Arm the live sender. Returns (broadcast, container path FreeSWITCH
        records the caller's leg into)."""
        self._require_gst()
        session = AmpSession(ip, zone_name, source)
        session.start()                       # raises AmpError if refused

        capture = RECORDINGS_DIR / f"live_zone{zone}.al"
        try:
            capture.unlink()                  # clear stale capture; record recreates it
        except FileNotFoundError:
            pass

        bc = _Broadcast(zone, "live", ip, session)
        bc.capture_path = capture
        bc.proc = subprocess.Popen(
            self._live_pipeline(ip, zone),
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        bc.thread = threading.Thread(target=self._run_live, args=(bc,), daemon=True)
        self._register(bc)
        bc.thread.start()
        logger.info("Live broadcast armed: zone=%s file=%s -> %s (%s)",
                    zone, capture, ip, zone_name)
        return bc, f"{CONTAINER_RECORDINGS_PREFIX}/{capture.name}"

    def stop(self, zone: str) -> bool:
        with self._lock:
            bc = self._active.get(zone)
        if bc is None:
            return False
        bc.stop()
        return True

    def active(self) -> list[dict]:
        with self._lock:
            return [
                {"zone": b.zone, "kind": b.kind, "ip": b.ip,
                 "zone_name": b.session.zone_name, "source": b.session.source,
                 "started_at": b.started_at}
                for b in self._active.values()
            ]

    # ---- internals ----

    @staticmethod
    def _require_gst():
        if not which("gst-launch-1.0"):
            raise AmpError(
                "gst-launch-1.0 is not installed — it is required to encode the "
                "L16 audio the amplifier expects")

    def _file_pipeline(self, wav_path: Path, ip: str) -> list[str]:
        return [
            "gst-launch-1.0", "-q",
            "filesrc", f"location={wav_path}", "!",
            "wavparse", "!",
            "audioconvert", "!",
            "audioresample", "!",
            f"audio/x-raw,format=S16BE,rate={L16_RATE},channels={L16_CHANNELS}", "!",
            "rtpL16pay", f"pt={L16_PAYLOAD_TYPE}", f"mtu={RTP_MTU}", "!",
            "udpsink", f"host={ip}", f"port={AMP_AUDIO_PORT}", "sync=true",
        ]

    def _live_tee_path(self, zone: str) -> str:
        return f"{LIVE_TEE_DIR}/pas-live-sent-zone{zone}.wav"

    def _live_pipeline(self, ip: str, zone: str = "") -> list[str]:
        # Caller audio arrives on stdin as headerless 8 kHz a-law; decode,
        # resample to the amp's 44.1 kHz and payload as L16. sync=false because
        # the write side is paced at real time (see _run_live).
        decode = [
            "gst-launch-1.0", "-q",
            "fdsrc", "fd=0", "!",
            "audio/x-alaw,rate=8000,channels=1", "!",
            "alawdec", "!",
            "audioconvert", "!",
            "audioresample", "!",
            f"audio/x-raw,format=S16BE,rate={L16_RATE},channels={L16_CHANNELS}", "!",
        ]
        to_amp = [
            "rtpL16pay", f"pt={L16_PAYLOAD_TYPE}", f"mtu={RTP_MTU}", "!",
            "udpsink", f"host={ip}", f"port={AMP_AUDIO_PORT}", "sync=false",
        ]
        if not LIVE_TEE:
            return decode + to_amp
        # Branch a copy of exactly what we transmit to disk, so the audio
        # leaving the Pi can be listened to. A complete file here with a broken
        # amp output means the loss is downstream, not in the sender.
        return decode + ["tee", "name=t", "t.", "!", "queue", "!"] + to_amp + [
            "t.", "!", "queue", "!", "audioconvert", "!", "wavenc", "!",
            "filesink", f"location={self._live_tee_path(zone)}",
        ]

    def _register(self, bc: _Broadcast):
        with self._lock:
            old = self._active.get(bc.zone)
            self._active[bc.zone] = bc
        if old is not None:
            logger.info("Replacing active broadcast on zone %s", bc.zone)
            old.stop()
        _send_led("BCAST:START")

    def _unregister(self, bc: _Broadcast):
        with self._lock:
            if self._active.get(bc.zone) is bc:
                del self._active[bc.zone]
            still_active = bool(self._active)
        bc.session.stop()                      # closes the amp's audio receiver
        if bc.capture_path is not None:
            try:
                bc.capture_path.unlink(missing_ok=True)
            except OSError:
                pass
        if not still_active:
            _send_led("BCAST:IDLE")
        logger.info("Broadcast ended: zone=%s kind=%s", bc.zone, bc.kind)

    def _watch_proc(self, bc: _Broadcast):
        try:
            _, stderr = bc.proc.communicate()
            if bc.proc.returncode not in (0, -15):   # -15 = our terminate()
                logger.error("GStreamer sender failed (rc=%s): %s", bc.proc.returncode,
                             (stderr or b"").decode(errors="replace")[-500:])
        finally:
            self._unregister(bc)

    def _run_live(self, bc: _Broadcast):
        """Tail the file FreeSWITCH records the caller into and feed it to the
        encoder, paced at real time so bursty flushes don't overrun the amp."""
        path = bc.capture_path
        opened = time.monotonic()
        total = 0
        first_at = None
        f = None
        buf = b""
        primed = False
        started = 0.0
        consumed = 0          # emitted + skipped, for the real-time baseline
        read_total = 0        # everything read off disk, to locate missing audio

        def push(chunk: bytes) -> bool:
            """Buffer, then emit exactly as much audio as real time owes.

            Deriving the amount from elapsed time (rather than sleeping once per
            frame) keeps the average rate exactly real time no matter what the
            per-write overhead is. The frame-scheduler this replaces lost ~30%:
            50 sleep+write+flush cycles a second cost ~9 ms each, so every 20 ms
            frame really took ~29 ms, the backlog grew until the runaway guard
            trimmed it, and that guard's ceiling became the standing lag.
            """
            nonlocal buf, primed, started, total, consumed
            buf += chunk
            if not primed:
                if LIVE_PRIME_KEEP and len(buf) > LIVE_PRIME_KEEP:
                    dropped = len(buf) - LIVE_PRIME_KEEP
                    buf = buf[-LIVE_PRIME_KEEP:]
                    logger.info("Live: skipped %d B of stale start-up audio (zone %s)",
                                dropped, bc.zone)
                primed = True
                started = time.monotonic()
                consumed = 0
            elif len(buf) > LIVE_MAX_BACKLOG:   # genuinely behind: resync
                drop = len(buf) - LIVE_MAX_BACKLOG
                drop -= drop % LIVE_FRAME_BYTES
                if drop:
                    buf = buf[drop:]
                    consumed += drop        # keeps the real-time baseline continuous
                    logger.warning("Live: sender behind, dropped %d B (zone %s)", drop, bc.zone)

            owed = int((time.monotonic() - started) * LIVE_RATE) - consumed
            while owed >= LIVE_FRAME_BYTES and len(buf) >= LIVE_FRAME_BYTES:
                try:
                    bc.proc.stdin.write(buf[:LIVE_FRAME_BYTES])
                except (BrokenPipeError, ValueError, AttributeError):
                    bc.stop_event.set()
                    return False
                buf = buf[LIVE_FRAME_BYTES:]
                consumed += LIVE_FRAME_BYTES
                total += LIVE_FRAME_BYTES       # actually emitted, for the log
                owed -= LIVE_FRAME_BYTES
            try:
                bc.proc.stdin.flush()           # one flush per batch, not per frame
            except (BrokenPipeError, ValueError, AttributeError):
                bc.stop_event.set()
                return False
            return True

        try:
            while f is None:                    # wait for record to create it
                if path.exists():
                    f = open(path, "rb")
                    break
                if bc.stop_event.is_set():
                    return
                if time.monotonic() - opened > LIVE_NO_WRITER_TIMEOUT:
                    logger.warning("Live capture never created (zone %s); aborting", bc.zone)
                    return
                time.sleep(0.02)

            while True:
                data = f.read(65536)
                if data:
                    read_total += len(data)
                    if first_at is None:
                        first_at = time.monotonic()
                        logger.info("Live: first audio after %.2fs (zone %s)",
                                    first_at - opened, bc.zone)
                    if not push(data):
                        break
                elif bc.stop_event.is_set():
                    while True:                 # drain the recorder's close-flush
                        tail = f.read(65536)
                        if not tail:
                            break
                        read_total += len(tail)
                        if not push(tail):
                            break
                    # Caller has hung up but we still hold several seconds of
                    # their speech (the recorder runs ~4 s behind). Play it out
                    # at real time rather than dropping the end of the sentence.
                    drain_until = time.monotonic() + LIVE_MAX_DRAIN
                    while buf and time.monotonic() < drain_until:
                        if not push(b""):
                            break
                        time.sleep(0.005)
                    break
                else:
                    if first_at is None and time.monotonic() - opened > LIVE_NO_WRITER_TIMEOUT:
                        logger.warning("Live capture never written (zone %s); aborting", bc.zone)
                        break
                    # No new bytes on disk yet, but keep feeding the amp from what
                    # we already hold — otherwise the buffer only drains when the
                    # recorder happens to flush, which is what starved the output.
                    if primed and not push(b""):
                        break
                    time.sleep(0.005)
            # Report the full accounting, not just what went out: if audio was
            # received but never reached the amp, it is sitting in one of these.
            logger.info(
                "Live: streamed %d B (%.1fs) | left unplayed %d B (%.1fs) | "
                "read %d B (%.1fs) over %.1fs wall | zone %s",
                total, total / float(LIVE_RATE),
                len(buf), len(buf) / float(LIVE_RATE),
                read_total, read_total / float(LIVE_RATE),
                time.monotonic() - (first_at or opened), bc.zone)
            if LIVE_TEE:
                logger.info("Live: audio we transmitted saved to %s — play it to "
                            "tell sender faults from amp/network faults",
                            self._live_tee_path(bc.zone))
        except Exception:
            logger.exception("Live sender failed (zone %s)", bc.zone)
        finally:
            if f is not None:
                f.close()
            if bc.proc is not None and bc.proc.stdin:
                try:
                    bc.proc.stdin.close()       # EOF -> encoder drains and exits
                except OSError:
                    pass
                try:
                    bc.proc.wait(timeout=LIVE_MAX_DRAIN)
                except subprocess.TimeoutExpired:
                    bc.proc.terminate()
            # The amp shuts its receiver the moment STOP arrives, so give it a
            # beat to finish playing what we already put on the wire.
            if bc.kind == "live":
                time.sleep(LIVE_TEARDOWN_GRACE)
            self._unregister(bc)


# Module-level singleton used by the API routes.
broadcaster = RtpBroadcaster()
