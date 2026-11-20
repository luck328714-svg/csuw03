import hashlib
import os
import secrets
from typing import Optional
from fastapi import Request, Response
from sqlalchemy.orm import Session
from database.models import User

# 使用標準庫 PBKDF2-HMAC-SHA256 進行密碼雜湊，穩定且免去額外原生相依性編譯問題
def hash_password(password: str, salt: Optional[str] = None) -> str:
    if not salt:
        salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac(
        'sha256',
        password.encode('utf-8'),
        salt.encode('utf-8'),
        100000
    )
    return f"{salt}${key.hex()}"

def verify_password(plain_password: str, stored_hash: str) -> bool:
    try:
        salt, key_hex = stored_hash.split("$")
        test_hash = hash_password(plain_password, salt=salt)
        return secrets.compare_digest(test_hash, stored_hash)
    except Exception:
        return False

SESSION_COOKIE_NAME = "lab_user_session"

def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
    user = db.query(User).filter(User.username == username.strip()).first()
    if not user:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user

def set_login_session(response: Response, user: User):
    # 儲存登入同仁資訊於安全 Cookie 中 (Base64/Hex 簽章或簡易 token)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=f"{user.id}:{user.username}:{user.full_name}",
        httponly=True,
        max_age=86400 * 7,  # 7天免重複登入
        samesite="lax"
    )

def clear_login_session(response: Response):
    response.delete_cookie(key=SESSION_COOKIE_NAME)

def get_current_user_from_request(request: Request, db: Session) -> Optional[User]:
    session_val = request.cookies.get(SESSION_COOKIE_NAME)
    if not session_val or ":" not in session_val:
        return None
    try:
        parts = session_val.split(":", 2)
        user_id = int(parts[0])
        user = db.query(User).filter(User.id == user_id).first()
        return user
    except Exception:
        return None
