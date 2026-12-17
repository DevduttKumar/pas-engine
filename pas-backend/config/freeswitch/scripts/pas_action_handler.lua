-- Action Handler - Routes user to Record or Live Broadcast
-- Based on pas_action_choice variable (1=Record, 2=Live Broadcast)

local action_choice = session:getVariable("pas_action_choice") or ""
local zone_number = session:getVariable("zone_entered") or ""

-- Debug logging
freeswitch.consoleLog("CRIT", "Action Handler: DEBUG zone_entered='" .. tostring(zone_number) .. "'\n")
freeswitch.consoleLog("CRIT", "Action Handler: DEBUG pas_action_choice='" .. tostring(action_choice) .. "'\n")

if zone_number == "" or zone_number == nil then
    freeswitch.consoleLog("CRIT", "Action Handler: ERROR - zone_entered is empty!\n")
    session:execute("playback", "/usr/share/freeswitch/sounds/custom/invalid_zone.wav")
    session:hangup()
    return
end

freeswitch.consoleLog("CRIT", "Action Handler: Choice=" .. action_choice .. ", Zone=" .. zone_number .. "\n")

if action_choice == "1" then
    -- Record Message
    freeswitch.consoleLog("CRIT", "Action Handler: User chose RECORD message\n")
    session:execute("execute_extension", "pas_do_record XML default")
    
elseif action_choice == "2" then
    -- Live Broadcast
    freeswitch.consoleLog("CRIT", "Action Handler: User chose LIVE BROADCAST\n")
    session:execute("execute_extension", "pas_live_broadcast XML default")
    
else
    -- Invalid choice - retry
    freeswitch.consoleLog("CRIT", "Action Handler: Invalid choice, retrying\n")
    session:execute("playback", "/usr/share/freeswitch/sounds/custom/invalid_choice.wav")
    session:execute("execute_extension", "pas_action_menu XML default")
end
