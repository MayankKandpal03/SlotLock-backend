from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from .core import engine, settings
from .core.errors import register_error_handlers
from .core.observability import register_observability
from .infra.realtime import changes_feed
from .route import auth, booking, events, hold, ops, venue
from .schema import ErrorResponse


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        async with Redis.from_url(
            settings.REDIS_URL.get_secret_value(),
            socket_connect_timeout=settings.REDIS_TIMEOUT_SECONDS,
            socket_timeout=settings.REDIS_TIMEOUT_SECONDS,
            # The limiter increments a counter. Retrying could count twice.
            retry=Retry(NoBackoff(), 0),
        ) as redis:
            app.state.redis = redis
            async with changes_feed() as feed:
                app.state.changes = feed
                yield
    finally:
        await engine.dispose()


problem = {
    "content": {
        "application/problem+json": {"schema": ErrorResponse.model_json_schema()}
    }
}
app = FastAPI(
    title="SlotLock",
    lifespan=lifespan,
    responses={
        "4XX": {**problem, "description": "Request failed"},
        "5XX": {**problem, "description": "Service failure"},
    },
)
register_error_handlers(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
    expose_headers=["Date", "Retry-After", "X-Request-ID"],
)
register_observability(app)
app.include_router(auth.router)
app.include_router(auth.profile_router)
app.include_router(ops.router)
app.include_router(venue.router)
app.include_router(hold.router)
app.include_router(events.router)
app.include_router(booking.router)
