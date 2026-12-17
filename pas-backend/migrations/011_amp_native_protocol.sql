-- 011: drive the amplifier over its native Autometers protocol.
--
-- Audio is no longer G.711 to a receiver we install on the amp. Instead we open
-- a control session on the amp's own TCP port and stream the RTP L16 the amp's
-- built-in receiver expects:
--
--   control : TCP  9999  ->  +[SOURCE][ZONE][START][][STATUS]-   (status 1 = accepted)
--   audio   : UDP  5009  ->  RTP L16, 44100 Hz, mono, big-endian, payload 96
--
-- The amp validates SOURCE and ZONE by NAME only — the sender's IP does not
-- need registering on the amp, so a Pi address change cannot break the PA.
--
-- ZONE is derived from the PAS zone number (zone 4 -> 'ZONE04') so the dialled
-- zone and the amp always agree; amp_zone_name overrides that for any unit that
-- does not follow the ZONE## convention. SOURCE ("user") defaults to PSB01, a
-- slot present in every amp's factory config.
--
-- NOTE: zone_number must be numeric for the ZONE## derivation to work. Existing
-- deployments use numeric zone numbers; the API validates new ones.

-- The amp's "user"/source slot we identify as, per zone.
ALTER TABLE zones ADD COLUMN IF NOT EXISTS amp_source_name VARCHAR(32) NOT NULL DEFAULT 'PSB01';

-- Optional override for the amp's zone name (normally derived from zone_number).
ALTER TABLE zones ADD COLUMN IF NOT EXISTS amp_zone_name VARCHAR(64);

-- Control port for the session handshake.
ALTER TABLE zones ADD COLUMN IF NOT EXISTS amp_control_port INTEGER NOT NULL DEFAULT 9999;

-- rtp_port now carries the amp's audio receiver port (was 5004 for the old
-- G.711 receiver we had to install ourselves).
ALTER TABLE zones ALTER COLUMN rtp_port SET DEFAULT 5009;
UPDATE zones SET rtp_port = 5009 WHERE rtp_port IS NULL OR rtp_port = 5004;

-- rtp_sender (the old GStreamer/raw A-B knob) is no longer read by any path;
-- kept in the schema for history rather than dropped.
