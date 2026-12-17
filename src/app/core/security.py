import asyncio
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import BoundedSemaphore

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import PwdlibError

from .config import settings
from .errors import UnavailableError

password_hasher = PasswordHash.recommended()
dummy_password = password_hasher.hash(secrets.token_urlsafe(32))
_password_slots = BoundedSemaphore(2)


def _call_hasher[T](operation: Callable[..., T], *args: str) -> T:
    # Cancellation of the awaiting request must not free a slot mid-hash.
    if not _password_slots.acquire(timeout=10):
        raise UnavailableError()
    try:
        return operation(*args)
    except PwdlibError as exc:
        raise UnavailableError() from exc
    finally:
        _password_slots.release()


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_call_hasher, password_hasher.hash, password)


async def verify_password(plain_password: str, hashed_password: str) -> bool:
    return await asyncio.to_thread(
        _call_hasher, password_hasher.verify, plain_password, hashed_password
    )


def create_access_token(user_id: int, session_id: str) -> str:
    """Create a JWT access token."""
    now = datetime.now(UTC)
    expiration = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "sid": session_id,
        "exp": expiration,
        "type": "access",
        "iat": now,
    }
    return jwt.encode(
        payload,
        settings.ACCESS_TOKEN_SECRET.get_secret_value(),
        algorithm=settings.ALGORITHM,
    )


def create_refresh_token(
    user_id: int, session_id: str, expiration: datetime, version: int
) -> str:
    """Create a JWT refresh token."""
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "jti": session_id,
        "exp": expiration,
        "iat": datetime.now(UTC),
        "ver": version,
    }
    return jwt.encode(
        payload,
        settings.REFRESH_TOKEN_SECRET.get_secret_value(),
        algorithm=settings.ALGORITHM,
    )


def decode_token(token: str, secret: str) -> dict:
    """Decode a JWT token."""
    try:
        return jwt.decode(
            token,
            secret,
            algorithms=[settings.ALGORITHM],
            options={"require": ["exp", "sub", "iat", "type"]},
        )
    except jwt.InvalidTokenError as exc:
        raise ValueError("Invalid or expired token") from exc


def new_session_id() -> str:
    """Cryptographically random identifier for each session."""
    return secrets.token_urlsafe(32)
