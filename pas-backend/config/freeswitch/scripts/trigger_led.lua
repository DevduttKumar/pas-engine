-- Fire-and-forget LED trigger.
-- MUST NOT block the call: the LED is a side-effect, not part of the audio path.
-- The previous version did a blocking wget to a hardcoded cloud IP (10.190.0.2),
-- which is unreachable from the Pi, so os.execute hung and the IVR never reached
-- the welcome prompt. Now: local API, short timeout, single try, backgrounded.
local msg = argv[1]
if msg then
    freeswitch.consoleLog("INFO", "LED trigger (async): " .. tostring(msg) .. "\n")
    local cmd = "wget -q -O /dev/null --timeout=2 --tries=1 "
        .. "'http://127.0.0.1:8000/api/dashboard/led-trigger?msg=" .. msg .. "' >/dev/null 2>&1 &"
    os.execute(cmd)
end
