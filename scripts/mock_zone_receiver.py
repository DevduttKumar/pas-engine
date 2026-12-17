"""Mock zone receiver — stands in for zone hardware during lab testing.

Two modes:

MULTICAST MODE (the product path — conformance-checks the RTP broadcaster):
    python3 mock_zone_receiver.py --multicast 239.1.1.3 --port 5004 [--wav out.wav]

  Joins the multicast group exactly like a zone speaker (IGMP), then validates
  the stream against the interface spec any amp vendor must meet:
    * RTP v2, payload type 8 (PCMA)
    * sequence numbers continuous (drops/reorders counted)
    * timestamps advancing 160 samples/packet (20 ms @ 8 kHz)
    * arrival pacing ~50 packets/sec
  --wav decodes the a-law payload to a playable 8 kHz WAV so a human can
  listen to exactly what a speaker would have played. Exit code 0 = stream
  conformed; 1 = violations seen. To simply HEAR the stream instead, use VLC
  (rtp://@239.1.1.3:5004) or GStreamer (see --help epilog).

LEGACY MODE (old Autometers unicast dialect — JSON control payload + RTP):
    python3 mock_zone_receiver.py --control-port 8080
"""

import argparse
import json
import socket
import struct
import sys
import threading
import time

GST_HINT = (
    "To hear the stream live:\n"
    "  gst-launch-1.0 udpsrc multicast-group=GROUP port=PORT auto-multicast=true "
    "! 'application/x-rtp,media=audio,clock-rate=8000,encoding-name=PCMA' "
    "! rtppcmadepay ! alawdec ! audioconvert ! autoaudiosink\n"
    "or VLC: vlc rtp://@GROUP:PORT"
)


# --- G.711 a-law decode (pure Python; avoids the removed audioop module) ---

def alaw2lin(data: bytes) -> bytes:
    out = bytearray(len(data) * 2)
    for i, byte in enumerate(data):
        byte ^= 0x55
        sign = byte & 0x80
        exponent = (byte & 0x70) >> 4
        mantissa = byte & 0x0F
        if exponent == 0:
            sample = (mantissa << 4) + 8
        else:
            sample = ((mantissa << 4) + 0x108) << (exponent - 1)
        if not sign:  # a-law sign bit 1 = positive (survives the 0x55 toggle)
            sample = -sample
        struct.pack_into("<h", out, i * 2, sample)
    return bytes(out)


def run_rtp(group: str | None, port: int, wav_path: str | None, idle_timeout: float,
            start_timeout: float = 30.0):
    """Receive + conformance-check an RTP stream.
    group given  -> join that multicast group (speaker-style, IGMP).
    group None   -> unicast: just listen on the port, like an amp with no SIP
                    stack being streamed to directly."""
    wait_start = time.monotonic()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("", port))
    if group:
        mreq = struct.pack("4s4s", socket.inet_aton(group), socket.inet_aton("0.0.0.0"))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        print(f"[MOCK SPEAKER] Joined multicast group {group}:{port} — waiting for RTP...")
    else:
        print(f"[MOCK SPEAKER] Listening for unicast RTP on port {port} — waiting...")
    sock.settimeout(0.5)

    packets = 0
    violations = 0
    seq_gaps = 0
    payload_bytes = 0
    last_seq = None
    last_ts = None
    payloads = []
    first_arrival = None
    last_arrival = None

    def violation(msg):
        nonlocal violations
        violations += 1
        if violations <= 20:
            print(f"[VIOLATION] {msg}")

    try:
        while True:
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                if last_arrival and time.monotonic() - last_arrival > idle_timeout:
                    print(f"[MOCK SPEAKER] Stream idle {idle_timeout}s — assuming announcement ended.")
                    break
                if last_arrival is None and time.monotonic() - wait_start > start_timeout:
                    print(f"[MOCK SPEAKER] No packets within {start_timeout}s — giving up.")
                    break
                continue

            now = time.monotonic()
            if first_arrival is None:
                first_arrival = now
                print(f"[MOCK SPEAKER] Stream started from {addr[0]}")
            last_arrival = now
            packets += 1

            if len(data) < 12:
                violation(f"packet {packets}: too short for an RTP header ({len(data)}B)")
                continue
            b0, b1, seq, ts, _ssrc = struct.unpack("!BBHII", data[:12])
            if (b0 >> 6) != 2:
                violation(f"packet {packets}: RTP version {(b0 >> 6)} != 2")
            pt = b1 & 0x7F
            if pt != 8:
                violation(f"packet {packets}: payload type {pt} != 8 (PCMA)")
            payload = data[12:]
            payload_bytes += len(payload)
            if len(payload) != 160:
                violation(f"packet {packets}: payload {len(payload)}B != 160B (20 ms G.711)")

            if last_seq is not None:
                expected = (last_seq + 1) & 0xFFFF
                if seq != expected:
                    seq_gaps += 1
                    violation(f"packet {packets}: seq {seq}, expected {expected}")
                elif last_ts is not None and ((ts - last_ts) & 0xFFFFFFFF) != len(payload):
                    violation(f"packet {packets}: timestamp step {(ts - last_ts) & 0xFFFFFFFF} != {len(payload)}")
            last_seq, last_ts = seq, ts

            if wav_path:
                payloads.append(payload)
            if packets % 250 == 0:
                elapsed = now - first_arrival
                print(f"[MOCK SPEAKER] {packets} packets, {elapsed:.1f}s, "
                      f"{packets / elapsed:.1f} pkt/s, {violations} violations")
    except KeyboardInterrupt:
        print("\n[MOCK SPEAKER] Interrupted.")

    if packets == 0:
        print("[MOCK SPEAKER] No packets received. Check: same LAN? IGMP snooping? "
              "sender TTL? group/port match the zone config?")
        return 1

    duration = (last_arrival - first_arrival) if packets > 1 else 0
    rate = packets / duration if duration else 0
    print("\n=== Conformance summary ===")
    print(f"  packets:        {packets}")
    print(f"  duration:       {duration:.1f}s  ({rate:.1f} pkt/s, spec ~50)")
    print(f"  audio:          {payload_bytes / 8000:.1f}s of G.711")
    print(f"  seq gaps:       {seq_gaps}")
    print(f"  violations:     {violations}")
    if duration > 2 and not (45 <= rate <= 55):
        print("  [VIOLATION] arrival rate outside 45-55 pkt/s — sender pacing broken")
        violations += 1

    if wav_path:
        import wave
        pcm = alaw2lin(b"".join(payloads))
        with wave.open(wav_path, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(pcm)
        print(f"  wrote {wav_path} — listen to verify what a speaker would have played")

    print("PASS" if violations == 0 else "FAIL")
    return 0 if violations == 0 else 1


# --- Legacy Autometers unicast dialect (JSON control payload + RTP counter) ---

def listen_control_port(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", port))
    print(f"[MOCK ZONE CONTROLLER] Listening for control payload on UDP port {port}...")
    while True:
        data, addr = sock.recvfrom(1024)
        try:
            payload = json.loads(data.decode("utf-8"))
            print("\n" + "=" * 50)
            print(f"[MOCK ZONE CONTROLLER] Received Payload from {addr}:")
            print(f"  Timestamp:   {payload.get('timestamp')}")
            print(f"  Zone Number: {payload.get('zone_number')}")
            print(f"  Caller ID:   {payload.get('caller_id')}")
            print(f"  Volume:      {payload.get('volume')}%")
            print(f"  Expect RTP:  port {payload.get('audio_stream_port')}")
            print("=" * 50 + "\n")
            threading.Thread(
                target=listen_rtp_dummy,
                args=(payload.get("audio_stream_port", 5004),), daemon=True).start()
        except Exception as e:
            print(f"[ERROR] Failed to parse payload: {e}")


def listen_rtp_dummy(port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(5.0)
    try:
        sock.bind(("0.0.0.0", port))
        print(f"[MOCK RTP] Started listening for RTP packets on port {port}...")
        packet_count = 0
        start_time = time.time()
        while time.time() - start_time < 15:
            try:
                sock.recvfrom(2048)
                packet_count += 1
                if packet_count % 50 == 0:
                    print(f"[MOCK RTP] Received {packet_count} RTP packets so far...")
            except socket.timeout:
                break
        print(f"[MOCK RTP] RTP Stream finished. Total packets received: {packet_count}")
    except OSError as e:
        print(f"[MOCK RTP] Port {port} might be in use or unavailable: {e}")
    finally:
        sock.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Mock zone receiver: multicast RTP conformance checker / legacy controller mock",
        epilog=GST_HINT, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--multicast", metavar="GROUP",
                        help="Join this multicast group and conformance-check the RTP stream")
    parser.add_argument("--unicast", action="store_true",
                        help="Listen for unicast RTP on --port (amp-style, no IGMP join)")
    parser.add_argument("--port", type=int, default=5004, help="RTP port (default 5004)")
    parser.add_argument("--wav", help="Write received audio to this WAV file")
    parser.add_argument("--idle-timeout", type=float, default=3.0,
                        help="End after this many silent seconds (default 3)")
    parser.add_argument("--control-port", type=int, default=8080,
                        help="Legacy mode: port for JSON control payloads")
    args = parser.parse_args()

    if args.multicast or args.unicast:
        sys.exit(run_rtp(args.multicast, args.port, args.wav, args.idle_timeout))
    try:
        listen_control_port(args.control_port)
    except KeyboardInterrupt:
        print("\nShutting down Mock Zone Controller.")
