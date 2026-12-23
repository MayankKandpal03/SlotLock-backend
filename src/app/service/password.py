import secrets
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..core import AsyncSessionLocal, hash_password, verify_password
from ..core.errors import (
    InvalidCredentialsError,
    InvalidResetError,
    InvalidSessionError,
)
from ..core.observability import logger
from ..model import User
from .auth import get_active_session, lock_verified_user, logout_sessions
from .mailer import send_reset_email


async def _replace_password(
    db: AsyncSession, user: User, password_hash: str, *, keep_session: str | None = None
) -> None:
    user.hashed_password = password_hash
    user.password_reset_hash = None
    user.password_reset_expires_at = None
    # Commit the password change and session revocations together.
    await logout_sessions(db, user.id, keep_session=keep_session)


async def change_password(
    db: AsyncSession,
    user_id: int,
    session_id: str,
    current_password: str,
    new_password: str,
) -> None:
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise InvalidSessionError()
    await db.commit()
    if not await verify_password(current_password, user.hashed_password):
        raise InvalidCredentialsError()

    password_hash = await hash_password(new_password)
    user = await lock_verified_user(db, user)
    await get_active_session(db, session_id, user_id, lock=True)
    await _replace_password(db, user, password_hash, keep_session=session_id)


async def request_password_reset(db: AsyncSession, email: str) -> None:
    token = secrets.token_urlsafe(32)
    registered_email = await db.scalar(
        update(User)
        .where(User.email == email, User.is_active.is_(True))
        .values(
            password_reset_hash=sha256(token.encode()).hexdigest(),
            password_reset_expires_at=datetime.now(UTC) + timedelta(minutes=15),
        )
        .returning(User.email)
    )
    await db.commit()
    if registered_email:
        await send_reset_email(registered_email, token)


async def deliver_password_reset(email: str) -> None:
    try:
        async with AsyncSessionLocal() as db:
            await request_password_reset(db, email)
    except Exception as exc:  # noqa: BLE001
        # The response has been sent. SMTP and database exceptions may contain secrets.
        logger.error("deliver_password_reset_failed", error=type(exc).__name__)


async def reset_password(db: AsyncSession, token: str, new_password: str) -> int:
    match = select(User).where(
        User.password_reset_hash == sha256(token.encode()).hexdigest(),
        User.is_active.is_(True),
    )
    expires_at = await db.scalar(
        match.with_only_columns(User.password_reset_expires_at)
    )
    if expires_at is None or expires_at <= datetime.now(UTC):
        raise InvalidResetError()

    # Release the read connection, then recheck single use and expiry under the lock.
    await db.commit()
    password_hash = await hash_password(new_password)
    user = await db.scalar(
        match.with_for_update().execution_options(populate_existing=True)
    )
    if not user or not user.password_reset_expires_at:
        raise InvalidResetError()
    if user.password_reset_expires_at <= datetime.now(UTC):
        raise InvalidResetError()
    await _replace_password(db, user, password_hash)
    return user.id
