#!/usr/bin/env python3
"""Command-line client for the PAS IP-config listener (services/ip_config_listener.py).

The client's acceptance test drives that listener with Hercules, which is Windows-only.
This is the same protocol from any machine with Python — for development, for testing
from a Mac or Linux box, and for a technician who doesn't have Hercules to hand. The Pi
cannot tell the difference: it is the same UDP text on the wire.

    export PAS_IP_SECRET=your-shared-secret

    # Is it there, and is my secret right? Always start here.
    ./pas-ipcmd.py -H 192.168.1.40 ping

    # Don't know the Pi's address (or it's wrong)? Shout at the whole subnet.
    ./pas-ipcmd.py --broadcast ping

    ./pas-ipcmd.py -H 192.168.1.40 status
    ./pas-ipcmd.py -H 192.168.1.40 setip 192.168.1.50 255.255.255.0 192.168.1.1

    # The address is now live but NOT permanent. Talk to it on the NEW address:
    ./pas-ipcmd.py -H 192.168.1.50 confirm      # ...or it reverts on its own.
    ./pas-ipcmd.py -H 192.168.1.50 revert       # put the old address back now
"""
import argparse
import os
import socket
import sys

DEFAULT_PORT = 8082


def main() -> int:
    p = argparse.ArgumentParser(
        description="Talk to the PAS IP-config listener (the Hercules protocol).",
        epilog="A change made with setip is NOT permanent until you confirm it on the "
               "new address. That is the point: a wrong address cannot strand the unit.",
    )
    p.add_argument("-H", "--host", default="255.255.255.255",
                   help="Pi's current address (default: broadcast)")
    p.add_argument("-p", "--port", type=int, default=DEFAULT_PORT)
    p.add_argument("-s", "--secret", default=os.getenv("PAS_IP_SECRET", ""),
                   help="shared secret (default: $PAS_IP_SECRET)")
    p.add_argument("-b", "--broadcast", action="store_true",
                   help="send to 255.255.255.255 — reaches the Pi even on an unknown/wrong address")
    p.add_argument("-t", "--timeout", type=float, default=60.0,
                   help="seconds to wait for a reply (setip can take a while: the interface bounces)")

    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ping")
    sub.add_parser("status")
    sub.add_parser("confirm")
    sub.add_parser("revert")
    s = sub.add_parser("setip")
    s.add_argument("address")
    s.add_argument("netmask", help="dotted (255.255.255.0) or prefix (24)")
    s.add_argument("gateway")
    s.add_argument("window", nargs="?", help="seconds to confirm within (default 120, max 900)")

    a = p.parse_args()
    if not a.secret:
        print("error: no secret. Pass --secret or set PAS_IP_SECRET.", file=sys.stderr)
        return 2

    parts = [a.cmd.upper(), a.secret]
    if a.cmd == "setip":
        parts += [a.address, a.netmask, a.gateway]
        if a.window:
            parts.append(a.window)

    host = "255.255.255.255" if a.broadcast else a.host
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if host == "255.255.255.255":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(a.timeout)

    try:
        sock.sendto(" ".join(parts).encode(), (host, a.port))
    except OSError as e:
        print(f"error: could not send to {host}:{a.port} ({e})", file=sys.stderr)
        return 1

    # A setip draws up to TWO replies:
    #   ACCEPTED — sent before the interface moves, so it reliably reaches us;
    #   APPLIED  — sent afterwards from the NEW address, so a stateful firewall on this
    #              machine may drop it. Its absence means nothing is wrong.
    # Broadcast can be answered by several devices, so there we collect everything.
    broadcast = host == "255.255.255.255"
    replies = accepted = 0
    while True:
        try:
            data, src = sock.recvfrom(4096)
        except socket.timeout:
            break
        text = data.decode(errors="replace").strip()
        print(f"{src[0]}: {text}")
        replies += 1
        if broadcast:
            continue
        if text.startswith("ACCEPTED"):
            accepted += 1
            sock.settimeout(min(15.0, a.timeout))  # brief grace for the bonus reply
            continue
        break

    if accepted and replies == accepted:
        print("\nNo second reply — this is normal, not a failure: the device answers on the\n"
              "new address now, and your firewall drops replies from an address you didn't\n"
              "send to. Verify and make it permanent with:\n"
              f"  {sys.argv[0]} -H <new-address> status\n"
              f"  {sys.argv[0]} -H <new-address> confirm", file=sys.stderr)
        return 0

    if not replies:
        print(f"no reply from {host}:{a.port} within {a.timeout:g}s.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
