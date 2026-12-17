import re
from time import perf_counter
from uuid import uuid4

import structlog
from fastapi import FastAPI, Request
from prometheus_client import Counter, Histogram

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.JSONRenderer(),
    ]
)
logger = structlog.get_logger(__name__)
requests = Counter(
    "slotlock_requests", "HTTP responses by route and status", ["route", "status"]
)
latency = Histogram("slotlock_request_seconds", "Time to response headers", ["route"])
holds = Counter("slotlock_holds", "New hold receipts")
confirms = Counter("slotlock_confirms", "New confirmed bookings")
redis_failures = Counter("slotlock_redis_failures", "Redis errors", ["operation"])


def redis_degraded(operation: str, exc: Exception) -> None:
    redis_failures.labels(operation).inc()
    logger.warning("redis_degraded", operation=operation, error=type(exc).__name__)


def register_observability(app: FastAPI) -> None:
    @app.middleware("http")
    async def observe_request(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", "")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", request_id):
            request_id = uuid4().hex
        request.state.request_id = request_id
        tokens = structlog.contextvars.bind_contextvars(request_id=request_id)
        start = perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            response.headers.setdefault("Cache-Control", "no-store")
            route = getattr(request.scope.get("route"), "path", "unmatched")
            elapsed = perf_counter() - start
            latency.labels(route).observe(elapsed)
            requests.labels(route, str(response.status_code)).inc()
            logger.info(
                "http_request",
                method=request.method,
                route=route,
                status=response.status_code,
                duration_ms=round(elapsed * 1000, 2),
            )
            return response
        finally:
            structlog.contextvars.reset_contextvars(**tokens)
