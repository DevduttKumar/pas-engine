-- 009: Per-zone delivery method.
--
-- 'sip'           = FreeSWITCH originates/bridges a SIP call to the zone's
--                   amplifier (sip_extension @ ip_address). Today's only path;
--                   every existing zone keeps this behavior via the DEFAULT.
-- 'rtp_multicast' = the API's RTP broadcaster streams raw G.711 RTP to the
--                   zone's multicast group (rtp_address:rtp_port). No SIP, no
--                   signaling; speakers subscribe to the group via IGMP.
--
-- rtp_port already exists in schema.sql (GStreamer-era column, default 5004);
-- the IF NOT EXISTS below covers databases created before it did.

ALTER TABLE zones ADD COLUMN IF NOT EXISTS broadcast_mode VARCHAR(20) NOT NULL DEFAULT 'sip';
ALTER TABLE zones ADD COLUMN IF NOT EXISTS rtp_address VARCHAR(45);
ALTER TABLE zones ADD COLUMN IF NOT EXISTS rtp_port INTEGER DEFAULT 5004;
