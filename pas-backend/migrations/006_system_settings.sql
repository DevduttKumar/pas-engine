-- 006_system_settings.sql
-- Runtime-editable key/value settings, edited from the dashboard Settings page.
-- Holds the IVR dial-in number and the alert (email/SNMP) configuration so the
-- admin can change them without editing .env and restarting the API.
--
-- Apply to the live DB (per HANDOFF.md):
--   sudo docker exec -i pas-postgres psql -U pas_admin -d pas_engine < pas-backend/migrations/006_system_settings.sql

CREATE TABLE IF NOT EXISTS system_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT,
    updated_at  TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Seed the current IVR dial-in number so the Settings page shows the live value.
-- (Matches the hardcoded ^9090$ that has always been in config/freeswitch/pas_ivr.xml.)
INSERT INTO system_settings (key, value) VALUES ('ivr_dialin_number', '9090')
ON CONFLICT (key) DO NOTHING;

-- First-login site wizard; appliance images ship incomplete until admin finishes setup.
INSERT INTO system_settings (key, value) VALUES ('setup_complete', 'false')
ON CONFLICT (key) DO NOTHING;
