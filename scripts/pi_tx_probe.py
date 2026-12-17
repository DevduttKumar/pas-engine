#!/usr/bin/env python3
"""Pi-side probe — RUN ON THE PI. Reports exactly what we transmit.

Streams audio to the amplifier's audio port using the SAME encoder pipeline the
live broadcast uses, and prints once per second how much it actually put on the
wire. Pair it with scripts/amp_rx_probe.py on the amp to compare the two ends:

    Pi says 1.00 x, amp says 1.00 x   -> the path is healthy
    Pi says 1.00 x, amp says < 1.00   -> loss on the network or at the amp
    Pi says > 1.20 x                  -> we are bursting; the amp will shred it

By default it does NOT open a control session, so the amp's own receiver stays
closed and amp_rx_probe.py can bind the port. Use --with-session to drive the
real amplifier instead (then the probe on the amp cannot run).

Usage on the Pi:
    # measure our own pacing against the amp probe (no session):
    python3 pi_tx_probe.py --ip 192.168.102.154 --seconds 20

    # real end-to-end through the amp's own receiver (listen to the speaker):
    python3 pi_tx_probe.py --ip 192.168.102.154 --with-session --zone 4 --user PSB01
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pas-backend"))
from services.rtp_broadcaster import (  # noqa: E402
    AMP_AUDIO_PORT, AmpSession, L16_PAYLOAD_TYPE, L16_RATE, RTP_MTU,
    LIVE_FRAME_BYTES, LIVE_FRAME_INTERVAL, amp_zone_name,
)


def tone_pipeline(ip: str, port: int) -> list[str]:
    """Same encoding as a live broadcast, fed by a steady test tone."""
    return [
        "gst-launch-1.0", "-q",
        "audiotestsrc", "wave=sine", "freq=440", "is-live=true", "!",
        "audioconvert", "!", "audioresample", "!",
        f"audio/x-raw,format=S16BE,rate={L16_RATE},channels=1", "!",
        "rtpL16pay", f"pt={L16_PAYLOAD_TYPE}", f"mtu={RTP_MTU}", "!",
        "udpsink", f"host={ip}", f"port={port}", "sync=true",
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ip", required=True, help="amplifier IP")
    ap.add_argument("--port", type=int, default=AMP_AUDIO_PORT)
    ap.add_argument("--seconds", type=int, default=20)
    ap.add_argument("--with-session", action="store_true",
                    help="open a real control session (amp plays it; amp probe cannot run)")
    ap.add_argument("--zone", default="4", help="PAS zone number (for --with-session)")
    ap.add_argument("--user", default="PSB01", help="amp user/source slot")
    args = ap.parse_args()

    session = None
    if args.with_session:
        zname = amp_zone_name(args.zone)
        session = AmpSession(args.ip, zname, args.user)
        session.start()          # raises if the amp refuses
        print(f"session accepted: [{args.user}] / [{zname}] -> {args.ip}")
    else:
        print("no control session (so amp_rx_probe.py can bind the port on the amp)")

    print(f"sending {args.seconds}s of 440 Hz tone -> {args.ip}:{args.port}")
    print(f"frame pacing: {LIVE_FRAME_BYTES} B every {LIVE_FRAME_INTERVAL*1000:.0f} ms "
          "(same as live broadcast)")

    proc = subprocess.Popen(tone_pipeline(args.ip, args.port),
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t0 = time.monotonic()
    try:
        for s in range(1, args.seconds + 1):
            time.sleep(1.0)
            if proc.poll() is not None:
                err = (proc.stderr.read() or b"").decode(errors="replace")[-400:]
                print(f"encoder exited early (rc={proc.returncode}): {err}")
                break
            print(f"  t={s:>3}s  sending…")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        if session is not None:
            session.stop()
            print("session closed (STOP sent)")

    print(f"\ndone — {time.monotonic() - t0:.1f}s elapsed.")
    print("Now compare with amp_rx_probe.py output on the amp:")
    print("  amp audio/s ~1.00  -> path healthy")
    print("  amp audio/s <1.00  -> packets lost between Pi and amp")
    print("  amp audio/s >1.20  -> bursting; amp will shred speech")


if __name__ == "__main__":
    main()
