-- migrations/003_zone_sip_extension.sql
--
-- Map each zone to its amplifier's SIP extension (the pjsua endpoint registered
-- to FreeSWITCH). The IVR broadcast originates/bridges to this extension instead
-- of a hardcoded value. Idempotent; apply to an existing DB with:
--   sudo docker exec -i pas-postgres psql -U pas_admin -d pas_engine \
--     < migrations/003_zone_sip_extension.sql

ALTER TABLE zones ADD COLUMN IF NOT EXISTS sip_extension VARCHAR(20);

-- Seed the test zone (zone 1 -> amp ext 1004) so the existing setup keeps working.
UPDATE zones SET sip_extension = '1004' WHERE zone_number = '1' AND sip_extension IS NULL;
