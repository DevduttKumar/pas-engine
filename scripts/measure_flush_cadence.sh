#!/bin/sh
# measure_flush_cadence.sh — RUN ON THE PI during a live call.
#
# Shows how often FreeSWITCH actually writes the caller's audio to the capture
# file. That cadence is the hard floor for live latency: we cannot send audio
# we have not been given yet.
#
#   grows ~32768 B every ~4s  -> still buffered (the fault we are chasing)
#   grows ~a few hundred B    -> unbuffered, per-frame (what we want)
#
#   sh scripts/measure_flush_cadence.sh [zone]

ZONE=${1:-4}
F="$HOME/pas-engine/pas-backend/recordings/live_zone${ZONE}.al"
echo "watching $F — start a live call now (Ctrl-C to stop)"
PREV=0
while true; do
    NOW=$(wc -c < "$F" 2>/dev/null)
    [ -z "$NOW" ] && NOW=0
    if [ "$NOW" -ne "$PREV" ]; then
        echo "  $(date +%H:%M:%S.%N | cut -c1-12)  size=${NOW}  grew=+$((NOW - PREV)) B"
        PREV=$NOW
    fi
    sleep 0.1
done
