# PA Speaker System Integration Guide

## Overview

This guide explains how to connect the PAS live broadcast system to your PA (Public Address) speakers.

## Supported PA System Types

### Option 1: SIP/VoIP Speakers (Recommended)

**Compatible Devices:**
- Barix Annuncicom/Exstreamer
- Axis Network Speakers
- CyberData VoIP Speakers
- Valcom VIP Series
- Any SIP-compliant IP speaker

**Connection Method:**
FreeSWITCH bridges the caller's audio to the speaker's SIP URI.

**Configuration:**

1. Add speakers to your database:
```sql
INSERT INTO pa_speakers (zone_number, sip_uri, description) VALUES
('1', 'sip:zone1@192.168.1.100', 'Platform 1 Speaker'),
('2', 'sip:zone2@192.168.1.101', 'Platform 2 Speaker'),
('3', 'sip:zone3@192.168.1.102', 'Main Hall Speaker');
```

2. Update FreeSWITCH dialplan to bridge to speaker:
```xml
<!-- In pas_ivr.xml -->
<extension name="pas_live_broadcast">
  <condition field="destination_number" expression="^pas_live_broadcast$">
    <action application="set" data="pas_broadcast_zone=${zone_entered}"/>
    <action application="set" data="speaker_uri=sip:zone${zone_entered}@your-speaker-ip"/>
    <action application="bridge" data="{absolute_codec_string=PCMU}sofia/internal/${speaker_uri}"/>
  </condition>
</extension>
```

### Option 2: Analog Speakers with Audio Card

**Hardware Required:**
- Multi-channel audio card (e.g., Digium TDM card)
- Audio amplifier per zone
- Analog speakers

**Connection Method:**
FreeSWITCH outputs audio to specific card channels.

**Configuration:**

1. Configure FreeSWITCH to use the audio card:
```xml
<!-- In autoload_configs/portaudio.conf.xml -->
<configuration name="portaudio.conf" description="PortAudio Configuration">
  <settings>
    <param name="device" value="plughw:1,0"/>
  </settings>
</configuration>
```

2. Route audio to specific channel based on zone:
```lua
-- In pas_live_broadcast.lua
local zone = session:getVariable("zone_entered")
local channel = "plughw:1," .. (tonumber(zone) - 1)
session:execute("set", "pa_device=" .. channel)
```

### Option 3: RTP Multicast Speakers

**Compatible Devices:**
- Any RTP-capable speaker
- Software receivers (VLC, etc.)
- Barix Exstreamer in RTP mode

**Connection Method:**
FreeSWITCH streams audio to multicast addresses.

**Configuration:**

```xml
<!-- In pas_ivr.xml -->
<extension name="pas_live_broadcast">
  <condition field="destination_number" expression="^pas_live_broadcast$">
    <action application="set" data="pas_broadcast_zone=${zone_entered}"/>
    <!-- Zone 1 = 239.1.1.1:5004, Zone 2 = 239.1.1.2:5004, etc. -->
    <action application="set" data="rtp_multicast=239.1.1.${zone_entered}:5004"/>
    <action application="playback" data="tone_stream://%(2000,0,1000)"/>
    <action application="rtp_multicast" data="${rtp_multicast}"/>
  </condition>
</extension>
```

## Current Implementation (Testing Mode)

Right now, the system uses FreeSWITCH **conference** for testing:

```lua
-- Current test mode - echoes back to caller
session:execute("conference", "pas_broadcast_" .. zone .. "@default")
```

This allows you to test that audio is being captured and can be distributed.

## Next Steps

**Please provide:**

1. **What PA speaker hardware do you have?** (Brand/model)
2. **How are zones currently controlled?** (IP addresses? Physical switches?)
3. **What audio format do your speakers support?** (G.711, G.722, raw PCM?)
4. **Network diagram:** How are speakers connected? (Same network as PAS? Separate VLAN?)

Once you provide this information, I can:
- Write the exact dialplan configuration
- Set up proper zone-to-speaker mapping
- Configure audio codecs
- Test end-to-end audio flow

## Example: Barix Annuncicom Setup

```lua
-- Connect to Barix device for Zone 1
local zone = session:getVariable("zone_entered")
local barix_ip = "192.168.1." .. (100 + tonumber(zone))  -- Zone 1 = .101, Zone 2 = .102

freeswitch.consoleLog("CRIT", "Connecting to Barix at " .. barix_ip .. "\n")

-- Bridge to Barix SIP endpoint
session:execute("bridge", "sofia/internal/sip:barix@" .. barix_ip .. ":5060")
```

## Example: Multiple Speakers Per Zone (Conference)

If you have multiple speakers in one zone:

```lua
-- Start a conference for this zone
local conf_name = "pas_zone_" .. zone_number

-- Originate calls to all speakers in this zone
for _, speaker in ipairs(speakers_in_zone) do
    session:execute("conference_set_auto_outcall", speaker.sip_uri)
end

-- Join the conference (caller can speak, speakers can only listen)
session:execute("conference", conf_name .. "@default++flags{moderator}")
```
