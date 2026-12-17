import os

# --- DATABASE CONFIG ---
# Use localhost when running directly on VM, postgres when in Docker
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"), 
    "port": os.getenv("DB_PORT", "5432"),
    "dbname": os.getenv("DB_NAME", "pas_engine"),
    "user": os.getenv("DB_USER", "pas_admin"),
    "password": os.getenv("DB_PASSWORD", "super_secret_password")
}

# --- SECURITY ---
SECRET_KEY = os.getenv("SECRET_KEY", "pas_engine_super_secret_key_2026")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 24