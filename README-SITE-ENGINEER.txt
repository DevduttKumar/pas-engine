PAS ENGINE — NATIVE AMPLIFIER UPDATE (2026-07-24)
Instructions for the site engineer (Windows laptop, same LAN as the Pi)

WHAT THIS UPDATE DOES
  - Announcements are now delivered over the amplifier's OWN protocol. The Pi
    opens a control session on the amp (TCP 9999) and streams audio to the
    amp's built-in receiver (UDP 5009).
  - NOTHING has to be installed or kept running on the amplifier any more.
    The old hand-started "gst-launch" receiver is no longer used — which means
    a power-cycle can no longer leave the PA silent.
  - The amp identifies a broadcast by two names: a USER (source slot, usually
    PSB01) and a ZONE (the amp's own name, e.g. ZONE04). Both are set per zone
    in the dashboard. A wrong name is now reported as a clear error instead of
    silence.

IMPORTANT — ZONE NUMBERS MUST MATCH THE AMPLIFIER
  The amp's zone name is derived from the zone number:  zone 4  ->  ZONE04.
  So look at the amplifier's config.xml, read the NAME of KEY ID 1, and give
  that zone the matching number in the dashboard:
        amp NAME=ZONE04   ->   create/edit the zone as zone number 4
  A caller then dials 4 and reaches that amplifier.

======================================================================
PART 1 — APPLY THE UPDATE ON THE PI  (about 10 minutes)
======================================================================
You need the Pi's IP address (below called PI-IP) and the 'ads' password.

From Windows PowerShell, in the folder containing the update file:

    scp pas-update-2026-07-24.tar.gz ads@PI-IP:~
    ssh ads@PI-IP

Then, on the Pi:

    tar -xzf pas-update-2026-07-24.tar.gz -C ~/pas-engine
    bash ~/pas-engine/deploy/apply-rtp-update.sh

Wait for it to finish (the dashboard rebuild takes a few minutes). At the end
it opens a real session on every zone's amplifier and prints PASS or FAIL per
zone. SUCCESS looks like "zone 4 : PASS" and "UPDATE COMPLETE".

======================================================================
PART 2 — THE AMPLIFIER (nothing to install)
======================================================================
No commands are needed on the amp. Do NOT start gst-launch any more.

If a previous visit left one running, stop it so it cannot hold the audio
device:

    pkill -f gst-launch

Only two things must be true on the amp, and both are factory defaults:
  * its config.xml KEY ID 1 has NAME=ZONE04 (or whatever this unit is called)
  * a source slot named PSB01 exists in that config.xml
The Pi's IP does NOT need to be registered on the amp.

======================================================================
PART 3 — CONFIGURE THE ZONE (dashboard)
======================================================================
Browser -> http://PI-IP:3000 -> login -> Zones -> edit (or add) the zone:

  - Zone Number   : the amplifier's zone number  (amp ZONE04  ->  4)
  - Zone Name     : any label, e.g. "Main Zone"
  - Amplifier IP  : the amp's IP (192.168.102.154 unless it changed)
  - Port          : 5009  (leave as-is)
  - User Name     : PSB01 (leave as-is unless the amp uses another slot)
  - Save

Then press "Test connection" in the same dialog. It must say:
    Accepted — amp ready ([PSB01] / [ZONE04])
If it reports a rejected ZONE or USER name, fix that field and test again.
This check takes two seconds and catches a wrong name before a real call.

======================================================================
PART 4 — TEST CALLS
======================================================================
From the softphone dial the IVR number, enter the PIN, choose the zone, then:

  TEST A (recorded): press 1, speak after the beep, press #, listen to the
    playback, press 1 to confirm. The announcement should play OUT OF THE
    AMP'S SPEAKER a moment later.

  TEST B (live): call again, choose the zone, press 2, speak — your voice
    should come out of the amp speaker (you hear silence in the phone while
    live — that is normal). Press # to end.

  TEST C (power-cycle): switch the amplifier OFF and ON again, wait for it to
    boot, then repeat TEST A WITHOUT running anything on the amp. It must work
    unattended — that is the whole point of this update.

WHAT TO SEND BACK
  - The PASS/FAIL lines from Part 1
  - The "Test connection" result from Part 3
  - Whether TEST A / B / C played on the amp speaker
  - If anything failed: the exact error text shown, and
    pm2 logs pas-api --nostream --lines 100
