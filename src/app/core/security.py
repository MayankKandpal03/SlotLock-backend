from datetime import datetime, timedelta

import jwt
from pwdlib import PasswordHash

from .config import settings

password_hasher = PasswordHash.recommended()

dummy_password = password_hasher.hash("ThisIsADummyPasswordForTimingPurposes123!")


async def hash_password(password: str) -> str:
    """Hash a password using the recommended hashing algorithm."""
    return password_hasher.hash(password)


async def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    return password_hasher.verify(plain_password, hashed_password)


def create_access_token(user_id: str) -> str:
    """Create a JWT access token."""
    now = datetime.now()
    expiration = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": user_id, "exp": expiration, "type": "access", "iat": now}
    return jwt.encode(
        payload,
        settings.ACCESS_TOKEN_SECRET.get_secret_value(),
        algorithm=settings.ALGORITHM,
    )


def create_refresh_token(
    user_id: str, session_id: str, expiration: datetime, version: str
) -> str:
    """Create a JWT refresh token."""
    payload = {
        "sub": user_id,
        "type": "refresh",
        "jti": session_id,
        "exp": expiration,
        "iat": datetime.now(),
        "ver": version,
    }
    return jwt.encode(
        payload,
        settings.REFRESH_TOKEN_SECRET.get_secret_value(),
        algorithm=settings.ALGORITHM,
    )

def decode_token(token:str, secret:str)-> dict:
    """Decode a JWT token."""
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[settings.ALGORITHM],
            options= {"require":["exp", "sub", "iat", "type"]} # require these claims to be present in the token
        )
        return payload
    except jwt.ExpiredSignatureError:
        raise ValueError("Token has expired")
    except jwt.InvalidTokenError:
        raise ValueError("Invalid token")