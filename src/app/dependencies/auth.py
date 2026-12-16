from time import time
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError

from ..core import settings
from ..core.errors import (
    InvalidSessionError,
    RateLimitError,
    UnavailableError,
    UntrustedOriginError,
)
from ..schema import AccessTokenPayload
from ..service.auth import validate_access_token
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


async def get_current_session(
    db: DBSession,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> AccessTokenPayload:
    if credentials is None:
        raise InvalidSessionError()
    return await validate_access_token(db, credentials.credentials)


CurrentSession = Annotated[AccessTokenPayload, Depends(get_current_session)]
