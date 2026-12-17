from fastapi import APIRouter, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
import bcrypt
import jwt
import datetime
from .config import SECRET_KEY, ALGORITHM, ACCESS_TOKEN_EXPIRE_HOURS
from .db import get_db_connection

router = APIRouter()

# Bearer-token guard for sensitive endpoints (system/alert configuration).
# The dashboard stores the login JWT as `pas_token` and sends it as
# `Authorization: Bearer <token>`. Most legacy /api routes remain open; new
# config endpoints require a valid admin token via Depends(require_admin).
_bearer = HTTPBearer(auto_error=True)


def require_admin(credentials: HTTPAuthorizationCredentials = Depends(_bearer)) -> dict:
    """Verify the JWT issued at login. Returns the token payload or raises 401."""
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session expired, please log in again")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid authentication token")
    return payload

class LoginRequest(BaseModel):
    username: str
    password: str

@router.post("/login")
def login(request: LoginRequest):
    conn = get_db_connection(dict_cursor=False)
    cursor = conn.cursor()
    try:
        # Check if admin exists
        cursor.execute(
            "SELECT id, password_hash, role, client_id FROM admins WHERE username = %s AND is_active = TRUE", 
            (request.username,)
        )
        admin = cursor.fetchone()
        
        if not admin:
            raise HTTPException(status_code=401, detail="Invalid username or password")

        # Password Verification
        stored_hash = admin[1]
        if not bcrypt.checkpw(request.password.encode('utf-8'), stored_hash.encode('utf-8')):
            raise HTTPException(status_code=401, detail="Invalid username or password")
            
        # JWT Generation
        expire = datetime.datetime.utcnow() + datetime.timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
        payload = {
            "sub": request.username, 
            "role": admin[2], 
            "client_id": admin[3], 
            "exp": expire
        }
        token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
        
        return {
            "access_token": token, 
            "token_type": "bearer", 
            "role": admin[2], 
            "client_id": admin[3], 
            "message": "Login successful!"
        }
    finally:
        cursor.close()
        conn.close()


class PasswordChangeRequest(BaseModel):
    username: str
    current_password: str
    new_password: str

@router.post("/change-password")
def change_password(request: PasswordChangeRequest):
    """Change admin password"""
    conn = get_db_connection(dict_cursor=False)
    cursor = conn.cursor()
    try:
        # Verify current password
        cursor.execute(
            "SELECT id, password_hash FROM admins WHERE username = %s AND is_active = TRUE",
            (request.username,)
        )
        admin = cursor.fetchone()
        
        if not admin:
            raise HTTPException(status_code=404, detail="User not found")
        
        stored_hash = admin[1]
        if not bcrypt.checkpw(request.current_password.encode('utf-8'), stored_hash.encode('utf-8')):
            # 400, not 401: a wrong current password is a validation error, not a dead
            # session. The dashboard logs out on 401, so this must never be 401.
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        
        # Hash new password
        new_hash = bcrypt.hashpw(request.new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # Update password
        cursor.execute(
            "UPDATE admins SET password_hash = %s WHERE username = %s",
            (new_hash, request.username)
        )
        conn.commit()
        
        return {"status": "success", "message": "Password updated successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update password: {str(e)}")
    finally:
        cursor.close()
        conn.close()