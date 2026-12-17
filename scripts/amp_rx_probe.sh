#!/bin/sh
# amp_rx_probe.sh — amp-side probe. Reports what actually ARRIVES.
#
# BusyBox version of amp_rx_probe.py, for boards with no python3 (this one also
# has no timeout, tcpdump or xxd). It captures with gst-launch, which IS present.
#
# The amplifier expects RTP L16, 44100 Hz, mono = 88200 bytes/sec of audio,
# plus ~1% RTP header overhead. So a healthy real-time stream lands at roughly
# 88-90 KB per second:
#
#   ~88-90 KB/s   sender is pacing correctly (real time)
#   much higher   sender is BURSTING — the amp cannot absorb it and speech
#                 gets shredded ("hello" comes out as "Hhh")
#   much lower    starving — gaps, dropouts, or packet loss on the way
#
# Run this with NO broadcast session open, otherwise the amp's own receiver
# holds the port. Pair it with pi_tx_probe.py on the Pi (which deliberately
# does not open a session).
#
#   sh /home/root/amp_rx_probe.sh [port] [seconds]

PORT=${1:-5009}
SECS=${2:-20}
OUT=/tmp/amp_rx.raw
EXPECT=88200          # bytes of L16 audio per second

rm -f "$OUT"
gst-launch-1.0 -q udpsrc port="$PORT" ! filesink location="$OUT" >/dev/null 2>&1 &
RXPID=$!
sleep 1
if ! kill -0 "$RXPID" 2>/dev/null; then
    echo "could not listen on udp:$PORT"
    echo "(the amp's own receiver may hold it — end the broadcast session first)"
    exit 1
fi

echo "listening on udp:$PORT for ${SECS}s — start the audio now"
echo "  healthy is about 88000-90000 bytes per second"
echo ""

PREV=0
i=0
while [ "$i" -lt "$SECS" ]; do
    sleep 1
    i=$((i + 1))
    NOW=$(wc -c < "$OUT" 2>/dev/null)
    [ -z "$NOW" ] && NOW=0
    D=$((NOW - PREV))
    PREV=$NOW
    MS=$((D * 1000 / EXPECT))
    if [ "$D" -eq 0 ]; then
        V="NOTHING ARRIVING"
    elif [ "$D" -gt 110000 ]; then
        V="BURSTING - too fast, amp will drop audio"
    elif [ "$D" -lt 70000 ]; then
        V="STARVED - gaps/dropouts"
    else
        V="smooth (real time)"
    fi
    echo "  t=${i}s  ${D} bytes  ~${MS} ms of audio   $V"
done

kill "$RXPID" 2>/dev/null
sleep 1
TOTAL=$(wc -c < "$OUT" 2>/dev/null)
[ -z "$TOTAL" ] && TOTAL=0
AS=$((TOTAL / EXPECT))
AF=$(((TOTAL % EXPECT) * 10 / EXPECT))
echo ""
echo "TOTAL: $TOTAL bytes = ${AS}.${AF}s of audio over ${SECS}s wall clock"
echo "expected about ${SECS}.0s if the sender is pacing correctly"
echo "  less  -> we are starving the amp or losing packets"
echo "  more  -> we are bursting and the amp will shred speech"
rm -f "$OUT"
