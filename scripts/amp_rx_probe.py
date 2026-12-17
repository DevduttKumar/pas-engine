#!/usr/bin/env python3
"""Amp-side probe — RUN ON THE AMPLIFIER. Reports what actually arrives.

Binds the amp's audio port and prints, once per second, how much audio really
turned up: packet count, byte rate, how many SECONDS of audio that represents,
and whether it arrived smoothly or in bursts. The key number is "audio/s":

    audio/s ~= 1.00   the sender is pacing correctly (real time)
    audio/s  > 1.20   the sender is bursting — the amp cannot absorb it and
                      speech gets shredded ("hello" -> "Hhh")
    audio/s  < 0.80   the sender is starving — gaps and dropouts

IMPORTANT: the amplifier's own receiver also binds this port, but only while a
broadcast session is open. So run this probe when NO session is active, and have
the Pi send with scripts/pi_tx_probe.py (which does not open a session). If you
see "Address already in use", a session is still open — stop the broadcast first.

Usage on the amp:
    python3 amp_rx_probe.py                 # defaults to port 5009
    python3 amp_rx_probe.py --port 5009 --seconds 30
"""

import argparse
import socket
import time

L16_RATE = 44100          # amp's audio clock
L16_BYTES_PER_SAMPLE = 2  # 16-bit
RTP_HEADER = 12


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5009)
    ap.add_argument("--seconds", type=int, default=30)
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("0.0.0.0", args.port))
    except OSError as e:
        print(f"cannot bind udp:{args.port} — {e}")
        print("(the amp's own receiver may hold it — stop the broadcast session first)")
        return
    sock.settimeout(1.0)

    print(f"listening on udp:{args.port} for {args.seconds}s — start the audio now")
    print(f"{'sec':>4} {'pkts':>6} {'bytes':>9} {'audio/s':>8} {'max gap ms':>11}  verdict")

    t_end = time.monotonic() + args.seconds
    sec_start = time.monotonic()
    pkts = payload = 0
    last_pkt = None
    max_gap = 0.0
    sec = 0
    totals = [0, 0]           # packets, payload bytes
    first_seen = None

    while time.monotonic() < t_end:
        try:
            data, _ = sock.recvfrom(4096)
        except socket.timeout:
            data = None

        now = time.monotonic()
        if data:
            if first_seen is None:
                first_seen = now
            if last_pkt is not None:
                max_gap = max(max_gap, (now - last_pkt) * 1000.0)
            last_pkt = now
            pkts += 1
            payload += max(len(data) - RTP_HEADER, 0)

        if now - sec_start >= 1.0:
            sec += 1
            elapsed = now - sec_start
            audio_s = payload / (L16_BYTES_PER_SAMPLE * L16_RATE) / elapsed
            if pkts == 0:
                verdict = "NOTHING ARRIVING"
            elif audio_s > 1.20:
                verdict = "BURSTING — too fast, amp will drop audio"
            elif audio_s < 0.80:
                verdict = "STARVED — gaps/dropouts"
            else:
                verdict = "smooth (real time)"
            print(f"{sec:>4} {pkts:>6} {payload:>9} {audio_s:>8.2f} {max_gap:>11.0f}  {verdict}")
            totals[0] += pkts
            totals[1] += payload
            pkts = payload = 0
            max_gap = 0.0
            sec_start = now

    sock.close()
    if totals[0] == 0:
        print("\nNo packets received at all — the sender never reached this port.")
        return
    audio_total = totals[1] / (L16_BYTES_PER_SAMPLE * L16_RATE)
    print(f"\nTOTAL: {totals[0]} packets, {totals[1]} bytes = {audio_total:.1f}s of audio "
          f"over {args.seconds}s wall clock")
    print(f"average rate: {audio_total / args.seconds:.2f} x real time "
          "(1.00 is correct; >1 means the sender bursts, <1 means it starves)")


if __name__ == "__main__":
    main()
