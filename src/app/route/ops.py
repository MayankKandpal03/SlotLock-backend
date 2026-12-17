from secrets import compare_digest
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.exceptions import RedisError
from sqlalchemy import text

from ..core import settings
from ..core.errors import ForbiddenError
from ..core.observability import redis_degraded
from ..dependencies.db import DBSession

router = APIRouter(tags=["Operations"])
metrics_token = APIKeyHeader(name="X-Metrics-Token", auto_error=False)


@router.get("/healthz")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
async def readiness(db: DBSession, request: Request) -> dict[str, str]:
    await db.execute(text("SELECT 1"))
    await db.commit()
    try:
        await request.app.state.redis.ping()
    except (RedisError, OSError) as exc:
        redis_degraded("readiness", exc)
        return {"postgres": "ok", "redis": "degraded"}
    return {"postgres": "ok", "redis": "ok"}


@router.get(
    "/metrics",
    response_class=Response,
    responses={200: {"content": {"text/plain": {"schema": {"type": "string"}}}}},
)
async def metrics(token: Annotated[str | None, Depends(metrics_token)]) -> Response:
    secret = settings.METRICS_TOKEN
    if (
        not secret
        or not token
        or not compare_digest(secret.get_secret_value().encode(), token.encode())
    ):
        raise ForbiddenError()
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})
