import base64
import hashlib
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.config import settings


def _prehash(password: str) -> bytes:
    # bcrypt only accepts 72 bytes
    return base64.b64encode(hashlib.sha256(password.encode()).digest())


def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(_prehash(password), bcrypt.gensalt()).decode()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    # The raw form is how accounts created before pre-hashing were stored.
    for candidate in (_prehash(plain_password), plain_password.encode()):
        try:
            if bcrypt.checkpw(candidate, hashed_password.encode()):
                return True
        except ValueError:  # malformed hash, or a raw password over 72 bytes
            pass
    return False


def create_access_token(user_id: str) -> str:
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=settings.access_token_expire_minutes)
    return jwt.encode({"sub": user_id, "iat": now, "exp": expires}, settings.secret_key, algorithm=settings.algorithm)


def verify_token(token: str) -> tuple[str, datetime] | None:
    """The user id and the time of login, or None for anything that is not a valid, unexpired token of ours."""
    try:
        payload = jwt.decode(
            token, settings.secret_key, algorithms=[settings.algorithm], options={"require": ["exp", "iat", "sub"]}
        )
    except jwt.PyJWTError:
        return None
    return payload["sub"], datetime.fromtimestamp(payload["iat"], UTC)


def create_reset_token(user_id: str, hashed_password: str) -> str:
    """The password hash is part of the signing key, so the token dies with the password it replaces."""
    expires = datetime.now(UTC) + timedelta(minutes=30)
    key = settings.secret_key + hashed_password
    return jwt.encode({"sub": user_id, "exp": expires}, key, algorithm=settings.algorithm)


def reset_token_user(token: str) -> str | None:
    """The user a reset token claims to be for. Not proof: check it with reset_token_is_valid."""
    try:
        return jwt.decode(token, options={"verify_signature": False}).get("sub")
    except jwt.PyJWTError:
        return None


def reset_token_is_valid(token: str, hashed_password: str) -> bool:
    try:
        jwt.decode(
            token,
            settings.secret_key + hashed_password,
            algorithms=[settings.algorithm],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        return False
    return True
