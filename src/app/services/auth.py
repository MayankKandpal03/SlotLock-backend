import asyncio
import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from app.core.config import settings
from app.models.refresh_session import RefreshSession
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest, UserResponse
from psycopg.errors import UniqueViolation
from pwdlib import PasswordHash
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

password_hasher = PasswordHash.recommended()
_dummy_hash = password_hasher.hash(secrets.token_urlsafe(32))


class RegistrationConflict(Exception):
    """The submitted identifiers cannot be used for a new account."""


class AuthenticationError(Exception):
    """Credentials or session are invalid."""


@dataclass(frozen=True, repr=False)
class LoginTokens:
    access_token: str
    refresh_token: str


async def register_player(db: AsyncSession, request: RegisterRequest) -> UserResponse:
    password_hash = await asyncio.to_thread(
        password_hasher.hash, request.password.get_secret_value()
    )
    user = User(
        name=request.name,
        age=request.age,
        gender=request.gender,
        email=request.email,
        phone_number=request.phone_number,
        password_hash=password_hash,
    )
    try:
        async with db.begin():
            db.add(user)
            await db.flush()
            return UserResponse.model_validate(user)
    except IntegrityError as error:
        if isinstance(
            error.orig, UniqueViolation
        ) and error.orig.diag.constraint_name in (
            "users_email_key",
            "users_phone_number_key",
        ):
            raise RegistrationConflict(
                "Unable to create an account with those details."
            ) from None
        raise


def _issue_tokens(login: RefreshSession, now: datetime) -> LoginTokens:
    claims = {
        "sub": str(login.user_id),
        "sid": login.id,
        "ver": login.version,
        "iat": now,
        "iss": "slotlock",
        "aud": "slotlock-api",
    }
    key = settings.SECRET_KEY.get_secret_value()
    access_expiry = min(
        login.expires_at,
        now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )
    access = jwt.encode(
        {**claims, "type": "access", "exp": access_expiry},
        key,
        algorithm=settings.ALGORITHM,
    )
    refresh = jwt.encode(
        {**claims, "type": "refresh", "exp": login.expires_at},
        key,
        algorithm=settings.ALGORITHM,
    )
    login.refresh_token_hash = hashlib.sha256(refresh.encode()).hexdigest()
    return LoginTokens(access, refresh)


def _decode(token: str, kind: str) -> dict:
    try:
        claims = jwt.decode(
            token,
            settings.SECRET_KEY.get_secret_value(),
            algorithms=[settings.ALGORITHM],
            issuer="slotlock",
            audience="slotlock-api",
            options={"require": ["iat", "exp", "sid", "sub", "ver", "type"]},
        )
        if claims["type"] != kind:
            raise AuthenticationError()
        return claims
    except jwt.InvalidTokenError:
        raise AuthenticationError() from None


async def authenticate_user(db: AsyncSession, request: LoginRequest) -> LoginTokens:
    async with db.begin():
        user = await db.scalar(
            select(User).where(User.email == request.email).with_for_update()
        )
        valid = await asyncio.to_thread(
            password_hasher.verify,
            request.password.get_secret_value(),
            user.password_hash if user else _dummy_hash,
        )
        if not valid or user is None or user.status != "active":
            raise AuthenticationError("Invalid email or password")
        if settings.SINGLE_SESSION_PER_USER:
            await db.execute(
                delete(RefreshSession).where(RefreshSession.user_id == user.id)
            )
        now = datetime.now(UTC)
        login = RefreshSession(
            id=secrets.token_urlsafe(32),
            user_id=user.id,
            version=0,
            created_at=now,
            expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
        db.add(login)
        return _issue_tokens(login, now)


async def refresh_access_token(db: AsyncSession, token: str) -> LoginTokens:
    claims = _decode(token, "refresh")
    async with db.begin():
        login = await db.scalar(
            select(RefreshSession)
            .join(User)
            .where(
                RefreshSession.id == claims["sid"],
                User.status == "active",
            )
            .with_for_update(of=RefreshSession)
        )
        now = datetime.now(UTC)
        if (
            login is None
            or str(login.user_id) != claims["sub"]
            or login.expires_at <= now
        ):
            raise AuthenticationError()
        if login.version == claims["ver"] and secrets.compare_digest(
            login.refresh_token_hash, hashlib.sha256(token.encode()).hexdigest()
        ):
            login.version += 1
            login.expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
            return _issue_tokens(login, now)
        # Commit revocation before reporting a replay to the caller.
        await db.delete(login)
    raise AuthenticationError()


async def authenticated_player(db: AsyncSession, token: str) -> UserResponse:
    claims = _decode(token, "access")
    async with db.begin():
        user = await db.scalar(
            select(User)
            .join(RefreshSession)
            .where(
                RefreshSession.id == claims["sid"],
                RefreshSession.version == claims["ver"],
                RefreshSession.expires_at > datetime.now(UTC),
                User.status == "active",
            )
        )
        if user is None or str(user.id) != claims["sub"]:
            raise AuthenticationError()
        return UserResponse.model_validate(user)


async def logout_session(db: AsyncSession, token: str) -> None:
    claims = _decode(token, "refresh")
    async with db.begin():
        await db.execute(
            delete(RefreshSession).where(RefreshSession.id == claims["sid"])
        )
