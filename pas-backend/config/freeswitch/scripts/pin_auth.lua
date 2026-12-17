-- PIN Authentication Script - Verifies PIN against database
-- Supports barge-in with partial input handling
-- Compatible with BusyBox wget

-- Get session variables
local pin_entered = session:getVariable("pin_entered") or ""
local retry_count = tonumber(session:getVariable("pas_retry_count")) or 0

-- NEVER log the PIN itself. This log goes to the FreeSWITCH console, which is capped at
-- 100MB x 3 and is dumped wholesale into the field diagnostics bundle — so a PIN logged
-- here is a PIN sitting on disk for weeks and pasted into support tickets.
-- The digit COUNT is the part with diagnostic value (it distinguishes a partial entry from
-- a complete one); the value itself is not.
local function mask_pin(p)
    p = tostring(p or "")
    return string.rep("*", #p) .. " (" .. #p .. " digits)"
end

freeswitch.consoleLog("CRIT", "PIN Auth: Checking PIN=" .. mask_pin(pin_entered) ..
    ", Retry=" .. retry_count .. "\n")

-- Check if we have partial input (less than 4 digits)
local pin_length = string.len(pin_entered)
if pin_length < 4 then
    freeswitch.consoleLog("CRIT", "PIN Auth: Partial input " .. pin_length .. " digits, need more\n")
    session:setVariable("pas_retry_count", tostring(retry_count))
    session:execute("execute_extension", "pas_get_remaining_pin XML default")
    return
end

-- API configuration - use VM IP since FreeSWITCH is in host network mode
local API_BASE = "http://127.0.0.1:8000"

-- Function to verify PIN via API using BusyBox wget
function verify_pin(pin)
    local url = API_BASE .. "/api/passkeys/verify"
    -- BusyBox wget syntax (no --timeout option)
    local cmd = "wget -q -O - --post-data='pin=" .. pin .. "' " .. url .. " 2>&1"

    -- Log the endpoint, NOT the command line: the command embeds --post-data='pin=<PIN>'.
    freeswitch.consoleLog("CRIT", "PIN Auth: POST " .. url .. " pin=" .. mask_pin(pin) .. "\n")
    
    local handle = io.popen(cmd)
    local result = ""
    if handle then
        result = handle:read("*a")
        handle:close()
    end
    
    freeswitch.consoleLog("CRIT", "PIN Auth: API Response=" .. (result or "nil") .. "\n")
    
    -- Simple string check for valid:true
    if result and result ~= "" then
        if string.find(result, '"valid":true') or string.find(result, '"valid": true') then
            return true
        end
    end
    return false
end

-- Verify the PIN
local is_valid = verify_pin(pin_entered)

local function update_led(msg)
    local cmd = "wget -q -O /dev/null 'http://127.0.0.1:8000/api/dashboard/led-trigger?msg=" .. msg .. "' &"
    os.execute(cmd)
end

if is_valid then
    update_led("CALL:AUTH")
    freeswitch.consoleLog("CRIT", "PIN Auth: VALID PIN\n")
    session:setVariable("pas_pin_ok", "1")
    session:setVariable("pas_retry_count", "0")
    -- Stash the validated PIN so the call-audit logger can resolve the officer
    -- even on paths that never reach pas_confirm (live broadcast, abandoned).
    session:setVariable("pas_pin", pin_entered)
    session:execute("execute_extension", "pas_ask_zone XML default")
else
    -- Increment retry count
    retry_count = retry_count + 1
    session:setVariable("pas_retry_count", tostring(retry_count))
    
    freeswitch.consoleLog("CRIT", "PIN Auth: INVALID PIN, Retry=" .. retry_count .. "\n")
    
    -- Check if max retries reached (3 total attempts)
    if retry_count >= 3 then
        -- Terminal failure: caller could not authenticate. Record it for the audit log.
        session:setVariable("pas_outcome", "failed")
        session:setVariable("pas_fail_reason", "pin")
        session:execute("playback", "/usr/share/freeswitch/sounds/custom/max_retries.wav")
        session:hangup()
    else
        -- Play invalid PIN and retry
        session:execute("playback", "/usr/share/freeswitch/sounds/custom/invalid_pin.wav")
        session:execute("execute_extension", "pas_play_welcome XML default")
    end
end
