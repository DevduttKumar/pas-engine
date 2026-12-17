import bcrypt
import psycopg2
import sys
import os

# Important: Add parent directory to path so we can find 'app.config'
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.config import DB_CONFIG

def setup_admin():
    print("🛠️  Syncing Super Admin with Standardized Config...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()
        
        username = "super_admin"
        # Using the standardized master password
        password = "super_secret_password" 
        hashed = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # Ensure client 1 exists first
        cur.execute("INSERT INTO clients (id, name) VALUES (1, 'Main Railway Station') ON CONFLICT DO NOTHING")
        
        # Create or update admin
        cur.execute("""
            INSERT INTO admins (username, password_hash, role, client_id)
            VALUES (%s, %s, 'admin', 1)
            ON CONFLICT (username) 
            DO UPDATE SET password_hash = EXCLUDED.password_hash;
        """, (username, hashed))
        
        conn.commit()
        print(f"✅ Admin '{username}' is now in sync with Master Config.")
        cur.close(); conn.close()
    except Exception as e:
        print(f"❌ Setup Error: {e}")

if __name__ == "__main__":
    setup_admin()