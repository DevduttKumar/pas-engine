-- 007_setup_complete.sql
-- First-login site onboarding flag for appliance / factory-flash deployments.
--
-- Apply to an existing DB:
--   sudo docker exec -i pas-postgres psql -U pas_admin -d pas_engine \
--     < pas-backend/migrations/007_setup_complete.sql

INSERT INTO system_settings (key, value) VALUES ('setup_complete', 'false')
ON CONFLICT (key) DO NOTHING;

INSERT INTO system_settings (key, value) VALUES ('amp_ip', '')
ON CONFLICT (key) DO NOTHING;
