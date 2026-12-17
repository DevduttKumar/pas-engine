-- Zone Authentication Script - Verifies zone against database
-- Supports barge-in for single digit zone selection
-- Compatible with BusyBox wget

-- Get session variables
local zone_entered = session:getVariable("zone_entered") or ""
local zone_retry = tonumber(session:getVariable("pas_zone_retry")) or 0
local pin_entered = session:getVariable("pin_entered") or ""

freeswitch.consoleLog("CRIT", "Zone Auth: Checking Zone=" .. zone_entered .. ", Retry=" .. zone_retry .. "\n")

-- Check if we have a zone digit (single digit selection)
local zone_length = string.len(zone_entered)
if zone_length < 1 then
    -- No input received (user didn't press any key during barge-in)
    freeswitch.consoleLog("CRIT", "Zone Auth: No zone input received, will retry\n")
    -- Increment retry and play zone prompt again
    zone_retry = zone_retry + 1
    session:setVariable("pas_zone_retry", tostring(zone_retry))
    
    if zone_retry >= 3 then
        session:setVariable("pas_outcome", "failed")
        session:setVariable("pas_fail_reason", "zone")
        session:execute("playback", "/usr/share/freeswitch/sounds/custom/invalid_zone.wav")
        session:hangup()
    else
        session:execute("execute_extension", "pas_ask_zone XML default")
    end
    return
end

-- API configuration - use VM IP since FreeSWITCH is in host network mode
local API_BASE = "http://127.0.0.1:8000"

-- Function to verify zone via API
function verify_zone(zone_number)
    local url = API_BASE .. "/api/zones/verify"
    local cmd = "wget -q -O - --post-data='zone_number=" .. zone_number .. "' " .. url .. " 2>&1"
    
    freeswitch.consoleLog("CRIT", "Zone Auth: CMD=" .. cmd .. "\n")
    
    local handle = io.popen(cmd)
    local result = ""
    if handle then
        result = handle:read("*a")
        handle:close()
    end
    
    freeswitch.consoleLog("CRIT", "Zone Auth: API Response=" .. (result or "nil") .. "\n")
    
    -- Simple string check for valid:true
    if result and result ~= "" then
        if string.find(result, '"valid":true') or string.find(result, '"valid": true') then
            -- Pull the zone's delivery profile out of the response. Broadcasts
            -- are RTP-only (the amp has no SIP stack): the scripts hand off to
            -- the API's RTP broadcaster, which resolves unicast (amp IP) vs
            -- multicast (group) and the transmit engine from the database.
            local amp_ext = result:match('"sip_extension"%s*:%s*"([^"]*)"')
            local amp_ip = result:match('"ip_address"%s*:%s*"([^"]*)"')
            local bmode = result:match('"broadcast_mode"%s*:%s*"([^"]*)"') or "rtp_unicast"
            local rtp_addr = result:match('"rtp_address"%s*:%s*"([^"]*)"')
            local rtp_port = result:match('"rtp_port"%s*:%s*(%d+)')
            return true, amp_ext, amp_ip, bmode, rtp_addr, rtp_port
        end
    end
    return false, nil
end

-- Verify the zone
local is_valid, amp_ext, amp_ip, bmode, rtp_addr, rtp_port = verify_zone(zone_entered)

local function update_led(msg)
    local cmd = "wget -q -O /dev/null 'http://127.0.0.1:8000/api/dashboard/led-trigger?msg=" .. msg .. "' &"
    os.execute(cmd)
end

if is_valid then
    update_led("CALL:ZONE:" .. tostring(zone_entered))
    freeswitch.consoleLog("CRIT", "Zone Auth: VALID ZONE (amp ext=" .. tostring(amp_ext) .. ")\n")
    session:setVariable("pas_zone_ok", "1")
    session:setVariable("pas_zone_retry", "0")
    -- Stash the validated zone so the call-audit logger can resolve it on the
    -- live-broadcast / abandoned paths (which never reach pas_confirm).
    session:setVariable("pas_zone", zone_entered)
    -- Stash the zone's delivery profile for the broadcast scripts.
    if amp_ext and amp_ext ~= "" then
        session:setVariable("pas_amp_ext", amp_ext)
    end
    if amp_ip and amp_ip ~= "" then
        session:setVariable("pas_amp_ip", amp_ip)
    end
    session:setVariable("pas_broadcast_mode", bmode or "rtp_unicast")
    if rtp_addr and rtp_addr ~= "" then
        session:setVariable("pas_rtp_addr", rtp_addr)
    end
    if rtp_port and rtp_port ~= "" then
        session:setVariable("pas_rtp_port", rtp_port)
    end
    -- Go to action menu (Record or Live Broadcast)
    session:execute("execute_extension", "pas_action_menu XML default")
else
    -- Increment retry count
    zone_retry = zone_retry + 1
    session:setVariable("pas_zone_retry", tostring(zone_retry))
    
    freeswitch.consoleLog("CRIT", "Zone Auth: INVALID ZONE, Retry=" .. zone_retry .. "\n")
    
    -- Check if max retries reached (3 total attempts)
    if zone_retry >= 3 then
        session:setVariable("pas_outcome", "failed")
        session:setVariable("pas_fail_reason", "zone")
        session:execute("playback", "/usr/share/freeswitch/sounds/custom/invalid_zone.wav")
        session:hangup()
    else
        -- Play invalid zone and retry
        session:execute("playback", "/usr/share/freeswitch/sounds/custom/invalid_zone.wav")
        session:execute("execute_extension", "pas_ask_zone XML default")
    end
end
