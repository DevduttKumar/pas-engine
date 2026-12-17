-- migrations/002_ivr_scripts_and_log_columns.sql
--
-- Incremental migration for databases created from the original schema.sql.
-- Idempotent: safe to run repeatedly. Apply to an EXISTING database with:
--   psql "$DATABASE_URL" -f migrations/002_ivr_scripts_and_log_columns.sql
-- (Fresh databases get this from schema.sql automatically.)

-- 1. Columns the /api/logs handler and IVR recording flow expect on announcement_logs.
ALTER TABLE announcement_logs ADD COLUMN IF NOT EXISTS duration_seconds INTEGER DEFAULT 0;
ALTER TABLE announcement_logs ADD COLUMN IF NOT EXISTS file_path TEXT;

-- 2. IVR scripts table backing the TTS Studio (/api/ivr/scripts, /api/tts/*).
CREATE TABLE IF NOT EXISTS ivr_scripts (
    id SERIAL PRIMARY KEY,
    script_type VARCHAR(50) UNIQUE NOT NULL,
    name VARCHAR(100),
    text TEXT NOT NULL,
    voice VARCHAR(50) DEFAULT 'female_hi',
    is_active BOOLEAN DEFAULT TRUE,
    audio_url TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. Seed the standard prompt set so the Studio shows editable scripts out of the
--    box (update_script only UPDATEs existing rows). Defaults are placeholders an
--    admin edits + regenerates; ON CONFLICT keeps any edits already made.
INSERT INTO ivr_scripts (script_type, name, text, voice) VALUES
    ('welcome',          'Welcome Greeting',        'Welcome to the Public Announcement System.',                                         'female_en'),
    ('pin_entry',        'PIN Entry Prompt',        'Please enter your four digit PIN, followed by the hash key.',                        'female_en'),
    ('zone_selection',   'Zone Selection',          'Please enter the zone number you wish to address.',                                  'female_en'),
    ('recording_prompt', 'Recording Instruction',   'Please record your announcement after the beep. Press hash when you are finished.',  'female_en'),
    ('confirmation',     'Confirmation Message',    'Your announcement has been recorded and will be broadcast shortly.',                 'female_en'),
    ('goodbye',          'Goodbye Message',         'Thank you for using the Public Announcement System. Goodbye.',                       'female_en'),
    ('invalid_pin',      'Invalid PIN',             'The PIN you entered is invalid. Please try again.',                                  'female_en'),
    ('invalid_zone',     'Invalid Zone',            'The zone number you entered is invalid. Please try again.',                          'female_en'),
    ('emergency',        'Emergency Alert',         'Attention. This is an emergency announcement.',                                      'female_en'),
    ('after_hours',      'After Hours',             'The announcement system is currently unavailable. Please try during operational hours.', 'female_en'),
    ('maintenance',      'Maintenance Mode',        'The system is currently under maintenance. Please try again later.',                 'female_en'),
    ('custom',           'Custom Message',          'Custom announcement message.',                                                       'female_en')
ON CONFLICT (script_type) DO NOTHING;
