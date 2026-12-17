-- 010: SIP broadcasting removed — amps are packet-fed only (no SIP stack on
-- the amp). Delivery methods are now:
--   'rtp_unicast'   (default) — stream G.711 RTP direct to the amp's IP:port.
--                   One zone = one amp. Destination reuses zones.ip_address.
--   'rtp_multicast'           — stream to a group; any subscribed speaker
--                   plays. Kept for multi-speaker zones / all-call.
--
-- rtp_sender picks the Pi-side transmit engine per zone:
--   'auto'      — GStreamer if installed, built-in raw sender otherwise
--   'gstreamer' — force the GStreamer pipeline (loud error if missing)
--   'raw'       — force the built-in Python RTP sender
-- Both engines emit identical RTP packets; the knob exists for A/B testing
-- against amp firmware.
--
-- The IVR dial-in itself remains SIP (softphone -> FreeSWITCH); only the
-- amp leg changed. sip_extension stays in the schema for history but is no
-- longer read by any broadcast path.

UPDATE zones SET broadcast_mode = 'rtp_unicast' WHERE broadcast_mode = 'sip';
ALTER TABLE zones ALTER COLUMN broadcast_mode SET DEFAULT 'rtp_unicast';
ALTER TABLE zones ADD COLUMN IF NOT EXISTS rtp_sender VARCHAR(20) NOT NULL DEFAULT 'auto';
