-- Live Broadcast Handler — RTP-only (the amp has no SIP stack).
--
-- The API arms an RTP sender reading a FIFO; we record the caller's leg into
-- that FIFO (.al = headerless 8 kHz a-law via mod_sndfile — exactly the RTP
-- payload). The sender frames 160-byte packets every 20 ms to the zone's
-- destination: the amp's own IP (rtp_unicast, one zone = one amp) or a
-- multicast group (rtp_multicast). EOF on the FIFO (caller pressed # or hung
-- up) ends the stream. The API owns the BCAST LEDs.
--
-- History: this script used to bridge a SIP call to the amp's pjsua. That
-- path was removed 2026-07-22 when the amp firmware dropped its SIP stack.

local function update_led(msg)
    os.execute("wget -q -O /dev/null --timeout=2 --tries=1 "
        .. "'http://127.0.0.1:8000/api/dashboard/led-trigger?msg=" .. msg .. "' >/dev/null 2>&1 &")
end

local zone_number = session:getVariable("zone_entered") or ""

session:execute("playback", "/usr/share/freeswitch/sounds/custom/broadcast_start.wav")
session:execute("sleep", "200")
update_led("CALL:RECORDING")

-- Arm the sender synchronously — the response carries the FIFO path. The API
-- resolves the zone's destination and transmit engine from the database.
local handle = io.popen("wget -q -O - --post-data='zone_number=" .. zone_number ..
    "&source=live' http://127.0.0.1:8000/api/broadcast/start 2>&1")
local resp = ""
if handle then
    resp = handle:read("*a") or ""
    handle:close()
end
local fifo = resp:match('"fifo"%s*:%s*"([^"]*)"')
if fifo == nil then
    freeswitch.consoleLog("CRIT", "Live RTP: sender failed to arm for zone "
        .. zone_number .. " resp=" .. resp .. "\n")
    session:setVariable("pas_outcome", "failed")
    session:setVariable("pas_fail_reason", "rtp_sender")
    session:execute("playback", "/usr/share/freeswitch/sounds/custom/invalid_zone.wav")
    session:hangup()
    return
end

freeswitch.consoleLog("CRIT", "Live RTP: streaming caller (zone "
    .. zone_number .. ", fifo " .. fifo .. ")\n")

-- record honors playback_terminators, so # ends the live broadcast. 3600 s
-- cap; no silence detection (a PA announcement can legitimately pause).
session:execute("set", "playback_terminators=#")
session:execute("record", fifo .. " 3600")

-- Caller finished (# or hangup). FIFO EOF already stops the sender; the stop
-- call is belt-and-braces for early-teardown races.
os.execute("wget -q -O /dev/null --post-data='zone_number=" .. zone_number ..
    "' http://127.0.0.1:8000/api/broadcast/stop >/dev/null 2>&1 &")
session:setVariable("pas_outcome", "completed")
update_led("CALL:IDLE")
if session:ready() then
    session:execute("playback", "/usr/share/freeswitch/sounds/custom/goodbye.wav")
end
session:hangup()
