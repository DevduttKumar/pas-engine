-- PAS Confirmation Handler
-- confirmation.wav: press 1 to confirm + broadcast, press 2 to re-record.
-- After confirm we transfer to pas_record_done (goodbye + hangup). Using
-- transfer (not hangup from nested execute_extension) is required so the
-- caller always hears goodbye and the call drops cleanly.


-- Fire-and-forget LED trigger via the API (FreeSWITCH is host-networked, so 127.0.0.1
-- reaches the Pi's API, which relays to the LED daemon on UDP 8081).
local function update_led(msg)
    os.execute("wget -q -O /dev/null --timeout=2 --tries=1 "
        .. "'http://127.0.0.1:8000/api/dashboard/led-trigger?msg=" .. msg .. "' >/dev/null 2>&1 &")
end

local user_choice = session:getVariable("user_choice") or ""
local record_attempt = tonumber(session:getVariable("pas_record_attempt")) or 0
local uuid = session:getVariable("uuid") or ""
local pin_entered = session:getVariable("pin_entered") or ""
local zone_entered = session:getVariable("zone_entered") or ""

if not session:ready() then
    return
end

session:execute("log", "CRIT DEBUG LUA: user_choice=[" .. user_choice .. "]")

if user_choice == "2" then
    session:execute("log", "CRIT Confirm: re-recording")
    record_attempt = record_attempt + 1
    session:setVariable("pas_record_attempt", tostring(record_attempt))
    -- transfer resets dialplan depth (execute_extension nesting was deep already)
    session:execute("transfer", "pas_do_record XML default")
    return
end

-- Choice 1, empty (timeout after retries), or anything else: confirm and end.
session:execute("log", "CRIT Confirm: broadcasting announcement (choice=[" .. user_choice .. "])")
session:setVariable("pas_state", "RECORDING_DONE")
session:setVariable("pas_outcome", "completed")
session:setVariable("pas_pin", pin_entered)
session:setVariable("pas_zone", zone_entered)

-- Broadcast the recorded announcement to the zone. The API opens a control
-- session on the amp (TCP 9999) and only streams once the amp accepts it, then
-- sends RTP L16 to the amp's own receiver. The API owns the BCAST LEDs.
--
-- Read the response rather than fire-and-forget: if the amp refuses the session
-- (wrong zone name, unknown user) or is unreachable, the announcement never
-- plays, and the caller must be told instead of hearing a cheerful goodbye.
-- (The SIP originate path was removed 2026-07-22 with the amp's SIP stack.)
local record_path = "/shared/recordings/ann_" .. uuid .. ".wav"
session:execute("log", "CRIT Broadcasting recording (zone " .. zone_entered .. ")")
local bh = io.popen("wget -q -O - --post-data='zone_number=" .. zone_entered ..
    "&source=file&file=" .. record_path ..
    "' http://127.0.0.1:8000/api/broadcast/start 2>&1")
local bresp = ""
if bh then
    bresp = bh:read("*a") or ""
    bh:close()
end
local log_status = "completed"
local log_fail_reason = ""
if not bresp:match('"status"%s*:%s*"success"') then
    freeswitch.consoleLog("CRIT", "Broadcast FAILED for zone " .. zone_entered ..
        " resp=" .. bresp .. "\n")
    session:setVariable("pas_outcome", "failed")
    session:setVariable("pas_fail_reason", "amp_rejected")
    log_status = "failed"
    log_fail_reason = "amp_rejected"
    session:execute("playback", "/usr/share/freeswitch/sounds/custom/invalid_zone.wav")
end

-- Log the announcement to the DB (async; never block goodbye/hangup).
-- FreeSWITCH runs host-networked; API is on the host at 127.0.0.1:8000.
--
-- The REAL outcome must be sent. This endpoint defaults status to "completed", and it is
-- the only writer that runs on the confirmed-record path: esl_listener.py dedups on
-- call_uuid at CHANNEL_HANGUP and skips a uuid that is already logged. So posting without
-- a status filed every amp refusal as a green "Completed" — the caller heard the error
-- prompt, but the dashboard showed success for an announcement no area ever heard.
local post_data = "uuid=" .. uuid .. "&pin=" .. pin_entered .. "&zone=" .. zone_entered ..
    "&status=" .. log_status
if log_fail_reason ~= "" then
    post_data = post_data .. "&fail_reason=" .. log_fail_reason
end
local cmd = "wget -q -O /dev/null --post-data='" .. post_data ..
    "' http://127.0.0.1:8000/api/ivr/recording-complete >/dev/null 2>&1 &"
os.execute(cmd)

-- Leave nested dialplan stack; play goodbye + hangup in pas_record_done.
session:execute("transfer", "pas_record_done XML default")