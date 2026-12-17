-- migrations/004_ivr_studio_live_prompts.sql
--
-- Align the ivr_scripts table (what the TTS Studio edits + deploys) with the
-- prompts the dialplan (pas_ivr.xml) actually plays, so "Deploy to IVR" writes
-- correct audio. Two problems this fixes:
--
--   1. The seeded text for some prompts diverged from the live wording. e.g.
--      'confirmation' said "...recorded and will be broadcast shortly." with NO
--      press-1/press-2 instructions — deploying that would break the confirm
--      menu. We force the canonical text (identical to scripts/generate_ivr_
--      prompts.py) so the DB is the single source of truth.
--   2. Four prompts the dialplan plays were missing from the table entirely:
--      action_menu, broadcast_start, max_retries, invalid_choice.
--
-- Voice is set to female_en (Piper "Amy"); the IVR prompts are English.
-- ON CONFLICT DO UPDATE so this is idempotent and re-aligns existing rows.
--
-- Apply:
--   sudo docker exec -i pas-postgres psql -U pas_admin -d pas_engine \
--     < pas-backend/migrations/004_ivr_studio_live_prompts.sql

INSERT INTO ivr_scripts (script_type, name, text, voice) VALUES
    ('welcome',          'Welcome / PIN Entry',      'Welcome to the Public Announcement System. Please enter your four digit PIN.', 'female_en'),
    ('zone_selection',   'Zone Selection',           'Please enter the zone number you wish to address.',                            'female_en'),
    ('action_menu',      'Action Menu',              'To record an announcement, press one. For a live broadcast, press two.',       'female_en'),
    ('recording_prompt', 'Recording Instruction',    'Please record your announcement after the beep. Press the hash key when you are finished.', 'female_en'),
    ('confirmation',     'Confirmation Menu',        'To confirm and broadcast your announcement, press one. To record again, press two.', 'female_en'),
    ('broadcast_start',  'Broadcast Start (Live)',   'You are now live. Please make your announcement.',                             'female_en'),
    ('goodbye',          'Goodbye / Thank You',      'Thank you for using Public Address System.',                                   'female_en'),
    ('invalid_pin',      'Invalid PIN',              'The PIN you entered is invalid. Please try again.',                            'female_en'),
    ('invalid_zone',     'Invalid Zone',             'The zone number you entered is invalid. Please try again.',                    'female_en'),
    ('invalid_choice',   'Invalid Choice',           'Invalid choice. Please try again.',                                            'female_en'),
    ('max_retries',      'Max Retries',              'Maximum attempts exceeded. Goodbye.',                                          'female_en')
ON CONFLICT (script_type) DO UPDATE
    SET name  = EXCLUDED.name,
        text  = EXCLUDED.text,
        voice = EXCLUDED.voice,
        updated_at = NOW();
