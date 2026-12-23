import base64
import hashlib
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Request
from sqlalchemy.orm import Session
from app.config import settings
from app.models import User

def _fernet() -> Fernet:
    secret = settings.token_encryption_key or settings.session_secret
    if settings.is_production and not settings.token_encryption_key:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY must be set in production.")
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)

def encrypt_token(value: str | None) -> str | None:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii") if value else None

def decrypt_token(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise RuntimeError("Stored integration token cannot be decrypted; check TOKEN_ENCRYPTION_KEY.") from exc

def current_user(request: Request, db: Session) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db.get(User, int(user_id))
