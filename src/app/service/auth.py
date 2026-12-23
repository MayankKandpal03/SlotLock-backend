from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core import (
    create_access_token,
    create_refresh_token,
    decode_token,
    dummy_password,
    hash_password,
    new_session_id,
    settings,
    verify_password,
)
from ..core.errors import (
    DuplicateUserError,
    InvalidCredentialsError,
    InvalidRoleError,
    InvalidSessionError,
    SessionNotFoundError,
)
from ..model import RefreshSession, User, UserRole
from ..schema import (
    AccessTokenPayload,
    AccessTokenResponse,
    RefreshSessionResponse,
    RefreshTokenPayload,
    RegisterRequest,
    UserResponse,
)


async def register_service(
    db: AsyncSession, data: RegisterRequest, *, role: UserRole
) -> None:
    if role not in (UserRole.USER, UserRole.OWNER) or data.role != role:
        raise InvalidRoleError()

    password_hash = await hash_password(data.password)

    try:
        user = User(
            email=data.email,
            username=data.username,
            contact=data.contact,
            age=data.age,
            hashed_password=password_hash,
            role=role,
        )

        db.add(user)
        await db.commit()

    except IntegrityError as exc:
        await db.rollback()

        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise DuplicateUserError() from exc
        raise


async def authenticate_user(db: AsyncSession, email: str, password: str) -> User:
    user = await db.scalar(select(User).where(User.email == email))
    password_hash = user.hashed_password if user else dummy_password
    # Return the read connection before waiting for Argon2. Login rechecks under lock.
    await db.commit()
    password_ok = await verify_password(password, password_hash)
    if user is None or not user.is_active or not password_ok:
        raise InvalidCredentialsError()
    return user


def _idle_expiry(now: datetime, expires_at: datetime) -> datetime:
    return min(expires_at, now + timedelta(days=settings.REFRESH_TOKEN_IDLE_DAYS))


@dataclass(frozen=True, repr=False)
class LoginTokens:
    response: AccessTokenResponse
    refresh_token: str
    refresh_expires_at: datetime


def _tokens(session: RefreshSession, user: User) -> LoginTokens:
    return LoginTokens(
        response=AccessTokenResponse(
            user=UserResponse.model_validate(user),
            access_token=create_access_token(session.user_id, session.id),
        ),
        refresh_token=create_refresh_token(
            session.user_id, session.id, session.sliding_expiry, session.version
        ),
        refresh_expires_at=session.sliding_expiry.astimezone(UTC),
    )


async def lock_verified_user(db: AsyncSession, user: User) -> User:
    """Prevents a login or other operation from succeeding if the password changes during authentication."""
    verified_hash = user.hashed_password
    locked = await db.scalar(
        select(User)
        .where(User.id == user.id, User.is_active.is_(True))
        .with_for_update() # locks the user's database row until the transaction ends.
        .execution_options(populate_existing=True)
    )
    if locked is None or locked.hashed_password != verified_hash:
        raise InvalidCredentialsError()
    return locked


def _active_sessions(user_id: int):
    """Order live sessions by recent use, breaking ties by session ID."""
    now = datetime.now(UTC)
    return (
        select(RefreshSession)
        .where(
            RefreshSession.user_id == user_id,
            RefreshSession.sliding_expiry > now,
            RefreshSession.expires_at > now,
        )
        .order_by(RefreshSession.last_used_at.desc().nulls_last(), RefreshSession.id)
    )


async def create_login_token(
    db: AsyncSession,
    user: User,
    ip: str | None = None,
    user_agent: str | None = None,
) -> LoginTokens:
    user = await lock_verified_user(db, user)
    now = datetime.now(UTC)
    limit = 1 if settings.SINGLE_DEVICE_LOGIN else settings.MAX_SESSIONS
    # Reserve one slot for this login.
    keep = (
        _active_sessions(user.id).with_only_columns(RefreshSession.id).limit(limit - 1)
    )
    await db.execute(
        delete(RefreshSession).where(
            RefreshSession.user_id == user.id, RefreshSession.id.not_in(keep)
        )
    )

    expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    session = RefreshSession(
        id=new_session_id(),
        user_id=user.id,
        version=0,
        expires_at=expires_at,
        sliding_expiry=_idle_expiry(now, expires_at),
        last_used_at=now,
        ip=ip,
        user_agent=user_agent,
    )
    db.add(session)
    tokens = _tokens(session, user)
    await db.commit()
    return tokens


async def get_active_session(
    db: AsyncSession, session_id: str, user_id: int, *, lock: bool = False
) -> tuple[RefreshSession, User]:
    query = (
        select(RefreshSession, User)
        .join(RefreshSession.user)
        .where(
            RefreshSession.id == session_id,
            RefreshSession.user_id == user_id,
            User.is_active.is_(True),
        )
    )
    if lock:
        query = query.with_for_update(of=RefreshSession).execution_options(
            populate_existing=True
        )
    row = (await db.execute(query)).one_or_none()
    if row is None:
        raise InvalidSessionError()
    session, user = row
    if min(session.expires_at, session.sliding_expiry) <= datetime.now(UTC):
        raise InvalidSessionError()
    return session, user


@dataclass(frozen=True, repr=False)
class AuthenticatedUser:
    session: AccessTokenPayload
    user: User


async def validate_access_token(db: AsyncSession, token: str) -> AuthenticatedUser:
    try:
        payload = AccessTokenPayload.model_validate(
            decode_token(token, settings.ACCESS_TOKEN_SECRET.get_secret_value())
        )
    except ValueError as exc:
        raise InvalidSessionError() from exc
    _, user = await get_active_session(db, payload.sid, payload.user_id)
    return AuthenticatedUser(payload, user)


def _refresh_payload(token: str) -> RefreshTokenPayload:
    try:
        return RefreshTokenPayload.model_validate(
            decode_token(token, settings.REFRESH_TOKEN_SECRET.get_secret_value())
        )
    except ValueError as exc:
        raise InvalidSessionError() from exc


def refresh_cookie_matches(
    token: str | None, user_id: int, session_id: str | None = None
) -> bool:
    if not token:
        return False
    try:
        payload = _refresh_payload(token)
    except InvalidSessionError:
        return False
    return payload.user_id == user_id and (
        session_id is None or payload.jti == session_id
    )


async def rotate_access_token(
    db: AsyncSession,
    token: str,
    ip: str | None = None,
    user_agent: str | None = None,
) -> LoginTokens:
    payload = _refresh_payload(token)

    # Lock through commit so concurrent refreshes cannot both use one version.
    session, user = await get_active_session(
        db, payload.jti, payload.user_id, lock=True
    )
    if payload.ver != session.version:
        if payload.ver < session.version:
            await db.delete(session)
            await db.commit()
        raise InvalidSessionError()

    now = datetime.now(UTC)
    session.version += 1
    session.last_used_at = session.rotated_at = now
    session.sliding_expiry = _idle_expiry(now, session.expires_at)
    session.ip = ip
    session.user_agent = user_agent
    tokens = _tokens(session, user)
    await db.commit()
    return tokens


async def logout_session(db: AsyncSession, token: str | None) -> None:
    if not token:
        return
    try:
        payload = _refresh_payload(token)
    except InvalidSessionError:
        # Logout also clears stale or malformed cookies.
        return
    await db.execute(
        delete(RefreshSession).where(
            RefreshSession.user_id == payload.user_id, RefreshSession.id == payload.jti
        )
    )
    await db.commit()


async def logout_sessions(
    db: AsyncSession, user_id: int, *, keep_session: str | None = None
) -> None:
    query = delete(RefreshSession).where(RefreshSession.user_id == user_id)
    if keep_session is not None:
        query = query.where(RefreshSession.id != keep_session)
    await db.execute(query)
    await db.commit()


async def list_sessions(
    db: AsyncSession, user_id: int, session_id: str
) -> list[RefreshSessionResponse]:
    sessions = await db.scalars(_active_sessions(user_id))
    results = []
    for session in sessions:
        item = RefreshSessionResponse.model_validate(session)
        item.current = session.id == session_id
        results.append(item)
    return results


async def revoke_session(db: AsyncSession, user_id: int, session_id: str) -> None:
    removed = await db.scalar(
        delete(RefreshSession)
        .where(RefreshSession.user_id == user_id, RefreshSession.id == session_id)
        .returning(RefreshSession.id)
    )
    if removed is None:
        raise SessionNotFoundError()
    await db.commit()
