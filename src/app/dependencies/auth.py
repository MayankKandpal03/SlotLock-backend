from time import time
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError

from ..core import settings
from ..core.errors import (
    ForbiddenError,
    InvalidSessionError,
    RateLimitError,
    UnavailableError,
    UntrustedOriginError,
)
from ..model import User, UserRole
from ..schema import AccessTokenPayload
from ..service.auth import AuthenticatedUser, validate_access_token
from .db import DBSession


async def rate_limit_auth(request: Request) -> None:
    host = request.client.host if request.client else "unknown"
    minute, elapsed = divmod(int(time()), 60)
    key = f"slotlock:auth:{host}:{minute}"
    try:
        async with request.app.state.redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, 60)
            count, _ = await pipe.execute()
    except (RedisError, OSError) as exc:
        raise UnavailableError() from exc
    if count > settings.AUTH_REQUESTS_PER_MINUTE:
        raise RateLimitError(60 - elapsed)


async def require_trusted_origin(request: Request) -> None:
    # Non-browser clients may omit Origin. Reject any supplied untrusted origin.
    origin = request.headers.get("origin")
    if origin is not None and origin not in settings.cors_origins_list:
        raise UntrustedOriginError()


async def authenticate_request(
    db: DBSession,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> AuthenticatedUser:
    if credentials is None:
        raise InvalidSessionError()
    return await validate_access_token(db, credentials.credentials)


Identity = Annotated[AuthenticatedUser, Depends(authenticate_request)]


async def get_current_session(identity: Identity) -> AccessTokenPayload:
    return identity.session


async def get_current_user(identity: Identity) -> User:
    return identity.user


CurrentUser = Annotated[User, Depends(get_current_user)]
CurrentSession = Annotated[AccessTokenPayload, Depends(get_current_session)]


def require_role(*roles: UserRole):
    """Authorize against the current database role. Services check object scope."""
    async def check_role(user: CurrentUser) -> User:
        if user.role not in roles:
            raise ForbiddenError()
        return user

    return check_role
