-- migrations/schema.sql
--
-- THE FRESH-INSTALL SCHEMA. Postgres auto-loads this (and ONLY this) into an empty
-- data directory: docker-compose.yml mounts it at
--   /docker-entrypoint-initdb.d/init.sql
-- so a unit built from a clean volume never runs the numbered migrations.
--
-- ==> THEREFORE THIS FILE MUST ALWAYS EQUAL: this schema + migrations/0*.sql applied. <==
--
-- Every time you add a migration, fold it in here too. This file drifted behind
-- migrations 004, 005 and 011 once already, and the result was a fresh appliance whose
-- Zones screen, first-boot wizard and every broadcast failed with
-- `column z.amp_source_name does not exist` — while golden images, which ship an
-- already-migrated database, looked fine. The drift is invisible until someone builds
-- from scratch.
--
-- To check for drift, load this file into one empty database and
-- schema.sql + 0*.sql into another, then diff `pg_dump --schema-only` of the two.

-- 1. Clients
CREATE TABLE IF NOT EXISTS clients (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE
);

-- 2. Dashboard Admins
CREATE TABLE IF NOT EXISTS admins (
    id SERIAL PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(20) DEFAULT 'station_admin',
    client_id INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. IVR Passkeys (Officer PINs)
--    passkey is ALWAYS exactly 4 digits: the dialplan reads at most 4
--    (`play_and_get_digits 0 4 …`) and pin_auth.lua tops shorter entries up to 4, so a
--    longer PIN could be stored but never entered. Enforced in the API
--    (validate_officer_pin in app/main.py) rather than by a CHECK constraint, so that
--    units carrying legacy longer PINs still migrate cleanly.
CREATE TABLE IF NOT EXISTS passkeys (
    id SERIAL PRIMARY KEY,
    client_id INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    passkey VARCHAR(10) UNIQUE NOT NULL,
    name VARCHAR(100),
    is_active BOOLEAN DEFAULT TRUE
);

-- 4. Zones
--    The amplifier is driven over its native protocol: a control session on TCP
--    amp_control_port (9999) identified by [amp_source_name][ZONE##], then RTP L16
--    audio to rtp_port (5009). ZONE## is derived from zone_number (zone 4 -> ZONE04)
--    unless amp_zone_name overrides it.
--    sip_extension is LEGACY — retained and displayed, but no longer in the audio path.
CREATE TABLE IF NOT EXISTS zones (
    id SERIAL PRIMARY KEY,
    client_id INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    zone_number VARCHAR(10) NOT NULL,
    zone_name VARCHAR(100) NOT NULL,
    ip_address VARCHAR(45) DEFAULT '127.0.0.1',
    rtp_port INTEGER DEFAULT 5009,            -- migration 011: the amp's audio port
    control_port INTEGER DEFAULT 8080,        -- unused by current code
    default_volume INTEGER DEFAULT 75,        -- unused by current code
    sip_extension VARCHAR(20),                -- migration 003 (legacy)
    broadcast_mode VARCHAR(20) NOT NULL DEFAULT 'rtp_unicast',  -- 009, default set by 010
    rtp_address VARCHAR(45),                                     -- migration 009
    rtp_sender VARCHAR(20) NOT NULL DEFAULT 'auto',              -- migration 010
    -- is_active sits here, not last, so the column ORDER matches a migrated database
    -- (migrations append at the end). Keeps `pg_dump --schema-only` of a fresh unit and
    -- an updated unit byte-identical, which is how drift in this file gets caught.
    is_active BOOLEAN DEFAULT TRUE,
    amp_source_name VARCHAR(32) NOT NULL DEFAULT 'PSB01',        -- migration 011
    amp_zone_name VARCHAR(64),                                   -- migration 011
    amp_control_port INTEGER NOT NULL DEFAULT 9999               -- migration 011
);

-- 5. Logs
--    status mirrors the pas_outcome channel variable: 'abandoned' (initial, caller hung
--    up mid-flow), 'completed', or 'failed'. fail_reason is 'pin', 'amp_rejected' or
--    'rtp_sender'. Written once per call by services/esl_listener.py on CHANNEL_HANGUP.
CREATE TABLE IF NOT EXISTS announcement_logs (
    id SERIAL PRIMARY KEY,
    client_id INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    passkey_id INTEGER REFERENCES passkeys(id) ON DELETE SET NULL,
    zone_id INTEGER REFERENCES zones(id) ON DELETE SET NULL,
    call_uuid VARCHAR(100),
    status VARCHAR(50),
    duration_seconds INTEGER DEFAULT 0,       -- migration 002
    file_path TEXT,                           -- migration 002
    caller_number VARCHAR(50),                -- migration 008
    fail_reason VARCHAR(50),                  -- migration 008
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS service_uptime_daily (
    date DATE NOT NULL,
    service_name VARCHAR(50) NOT NULL,
    up_checks INTEGER DEFAULT 0,
    down_checks INTEGER DEFAULT 0,
    degraded_checks INTEGER DEFAULT 0,
    PRIMARY KEY (date, service_name)
);

-- 6. IVR scripts (TTS Studio)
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

-- Seed: EXACTLY the eleven prompts the live dialplan plays — no more, no fewer.
-- Cross-check against config/freeswitch/pas_ivr.xml (welcome, zone_selection,
-- action_menu, recording_prompt, confirmation, goodbye, invalid_pin, invalid_zone,
-- invalid_choice), pas_live_broadcast.lua (broadcast_start) and pin_auth.lua
-- (max_retries). A missing row means TTS Studio cannot regenerate that prompt and the
-- caller hears silence at that step.
--
-- Insert ORDER is deliberate: /api/ivr/scripts returns `ORDER BY id`, so this is the
-- order the TTS Studio lists them in. It reproduces the order a migrated database ends
-- up with (002's survivors, then 004's additions), so a fresh unit and an updated unit
-- present identically. Row ids themselves are not referenced anywhere — the API keys
-- everything on script_type.
INSERT INTO ivr_scripts (script_type, name, text, voice) VALUES
    ('welcome',          'Welcome / PIN Entry',    'Welcome to the Public Announcement System. Please enter your four digit PIN.',              'female_en'),
    ('zone_selection',   'Zone Selection',         'Please enter the zone number you wish to address.',                                         'female_en'),
    ('recording_prompt', 'Recording Instruction',  'Please record your announcement after the beep. Press the hash key when you are finished.', 'female_en'),
    ('confirmation',     'Confirmation Menu',      'To confirm and broadcast your announcement, press one. To record again, press two.',        'female_en'),
    ('goodbye',          'Goodbye / Thank You',    'Thank you for using Public Address System.',                                                'female_en'),
    ('invalid_pin',      'Invalid PIN',            'The PIN you entered is invalid. Please try again.',                                         'female_en'),
    ('invalid_zone',     'Invalid Zone',           'The zone number you entered is invalid. Please try again.',                                 'female_en'),
    ('action_menu',      'Action Menu',            'To record an announcement, press one. For a live broadcast, press two.',                    'female_en'),
    ('broadcast_start',  'Broadcast Start (Live)', 'You are now live. Please make your announcement.',                                          'female_en'),
    ('invalid_choice',   'Invalid Choice',         'Invalid choice. Please try again.',                                                         'female_en'),
    ('max_retries',      'Max Retries',            'Maximum attempts exceeded. Goodbye.',                                                       'female_en')
ON CONFLICT (script_type) DO NOTHING;

-- 7. Runtime-editable key/value settings, edited from the dashboard Settings page.
--    ivr_dialin_number also rewrites config/freeswitch/pas_ivr.xml in place.
--    ip_config_secret is deliberately NOT seeded: units ship fail-closed, and the
--    pas-ipcfg listener refuses every command until a secret is set in Settings.
CREATE TABLE IF NOT EXISTS system_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT,
    updated_at  TIMESTAMP NOT NULL DEFAULT NOW()
);

INSERT INTO system_settings (key, value) VALUES ('ivr_dialin_number', '9090')
ON CONFLICT (key) DO NOTHING;

INSERT INTO system_settings (key, value) VALUES ('setup_complete', 'false')
ON CONFLICT (key) DO NOTHING;

-- migration 007
INSERT INTO system_settings (key, value) VALUES ('amp_ip', '')
ON CONFLICT (key) DO NOTHING;
