import asyncio
from collections.abc import AsyncIterator
from time import time

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..dependencies.auth import CurrentSession
from ..dependencies.db import DBSession
from ..infra.realtime import Changes

router = APIRouter(tags=["Availability and holds"])


@router.get(
    "/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def events(request: Request, db: DBSession, session: CurrentSession):
    """Receive venue,court changes. A my- prefix marks personal holds or bookings. Zero refreshes that scope."""
    await db.commit()  # Don't occupy a pooled database connection while streaming.
    feed: Changes = request.app.state.changes

    async def stream() -> AsyncIterator[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=32)
        feed.listeners.add(queue)
        try:
            yield "data: 0,0\n\n"
            # Reauthenticate periodically, including when a session was revoked.
            deadline = min(session.exp, time() + 60)
            while (remaining := deadline - time()) > 0:
                try:
                    message = await asyncio.wait_for(queue.get(), min(remaining, 10))
                except TimeoutError:
                    yield ": heartbeat\n\n"
                else:
                    scope, _, target = message.partition(":")
                    if target:
                        kind, _, account = target.partition(":")
                        prefix = "my-" if account == session.sub else ""
                        yield f"event: {prefix}{kind}\ndata: {scope}\n\n"
                    else:
                        yield f"data: {scope}\n\n"
        finally:
            feed.listeners.discard(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store, no-transform"},
    )
