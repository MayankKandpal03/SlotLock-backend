from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from .core import engine, settings
from .core.errors import register_error_handlers
from .route.auth import profile_router, router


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
            yield
    finally:
        await engine.dispose()


app = FastAPI(lifespan=lifespan)
register_error_handlers(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(router)
app.include_router(profile_router)
