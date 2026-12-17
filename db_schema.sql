-- 1. Clients Table (The Core Station)
CREATE TABLE IF NOT EXISTS clients (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) UNIQUE NOT NULL,
    location VARCHAR(200),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Passkeys Table (Users/Dialers mapped to Client)
CREATE TABLE IF NOT EXISTS passkeys (
    id SERIAL PRIMARY KEY,
    client_id INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    pin VARCHAR(10) UNIQUE NOT NULL,
    description VARCHAR(100),
    is_active BOOLEAN DEFAULT TRUE
);

-- 3. Zones Table (Platforms/Areas mapped to Client)
CREATE TABLE IF NOT EXISTS zones (
    id SERIAL PRIMARY KEY,
    client_id INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    zone_code VARCHAR(20) NOT NULL,
    description VARCHAR(100),
    ip_address VARCHAR(45) DEFAULT '127.0.0.1',
    rtp_port INTEGER DEFAULT 5004,
    control_port INTEGER DEFAULT 8080,
    default_volume INTEGER DEFAULT 75,
    is_active BOOLEAN DEFAULT TRUE
);

-- 4. Announcement Logs Table (History mapped to everything)
CREATE TABLE IF NOT EXISTS announcement_logs (
    id SERIAL PRIMARY KEY,
    client_id INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    passkey_id INTEGER REFERENCES passkeys(id) ON DELETE SET NULL,
    zone_id INTEGER REFERENCES zones(id) ON DELETE SET NULL,
    call_uuid VARCHAR(100),
    file_path VARCHAR(500),
    status VARCHAR(50),
    duration_seconds INTEGER,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Add duration_seconds column if it doesn't exist (migration)
ALTER TABLE announcement_logs ADD COLUMN IF NOT EXISTS duration_seconds INTEGER;

-- 5. Admins Table (For Next.js Dashboard Login)
CREATE TABLE IF NOT EXISTS admins (
    id SERIAL PRIMARY KEY,
    username VARCHAR(50) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(20) DEFAULT 'station_admin',
    client_id INTEGER REFERENCES clients(id) ON DELETE CASCADE,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Dummy client (Patna Station) insert
INSERT INTO clients (name, location) VALUES ('Patna Rly Station', 'Patna, Bihar') ON CONFLICT DO NOTHING;

-- 6. IVR Scripts Table (For TTS Management)
CREATE TABLE IF NOT EXISTS ivr_scripts (
    id SERIAL PRIMARY KEY,
    script_type VARCHAR(50) UNIQUE NOT NULL,  -- welcome, pin_entry, zone_selection, recording_prompt, confirmation, goodbye, etc.
    name VARCHAR(100) NOT NULL,
    text TEXT NOT NULL,
    voice VARCHAR(50) DEFAULT 'female_hi',  -- female_hi, male_hi, female_en, etc.
    is_active BOOLEAN DEFAULT TRUE,
    audio_url VARCHAR(500),
    cache_key VARCHAR(200),
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Insert default IVR scripts (matching dashboard defaults)
INSERT INTO ivr_scripts (script_type, name, text, voice, is_active) VALUES
('welcome', 'Welcome Greeting', 'Welcome to the Public Announcement System. Please enter your PIN code.', 'female_hi', true),
('pin_entry', 'PIN Entry', 'Please enter your 4-digit PIN followed by the hash key.', 'female_hi', true),
('zone_selection', 'Zone Selection', 'Enter the zone number where you want to broadcast your message.', 'female_hi', true),
('recording_prompt', 'Recording Prompt', 'Please record your message after the tone. Press hash when finished.', 'female_hi', true),
('confirmation', 'Confirmation', 'Press 1 to re-record, or 2 to confirm and send.', 'female_hi', true),
('goodbye', 'Goodbye', 'Thank you for using the Public Announcement System. Goodbye.', 'female_hi', true),
('invalid_pin', 'Invalid PIN', 'Invalid PIN. Please try again.', 'female_hi', true),
('invalid_zone', 'Invalid Zone', 'Invalid zone. Please try again.', 'female_hi', true)
ON CONFLICT (script_type) DO NOTHING;
