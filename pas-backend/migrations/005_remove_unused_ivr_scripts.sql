-- migrations/005_remove_unused_ivr_scripts.sql
--
-- Remove the seeded ivr_scripts rows that the dialplan (pas_ivr.xml) never
-- plays, so the TTS Studio shows only the prompts that are actually part of the
-- live IVR. These were placeholders from the original seed and have no matching
-- <script_type>.wav in the call flow, so "Deploy to IVR" already skips them.
--
-- After this, the table holds exactly the 11 live prompts aligned by migration
-- 004 (welcome, zone_selection, action_menu, recording_prompt, confirmation,
-- broadcast_start, goodbye, invalid_pin, invalid_zone, invalid_choice,
-- max_retries).
--
-- Apply (after 004):
--   sudo docker exec -i pas-postgres psql -U pas_admin -d pas_engine \
--     < pas-backend/migrations/005_remove_unused_ivr_scripts.sql

DELETE FROM ivr_scripts
WHERE script_type IN ('pin_entry', 'emergency', 'after_hours', 'maintenance', 'custom');
