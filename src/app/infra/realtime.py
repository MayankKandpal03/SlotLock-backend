"""Committed changes invalidate authenticated clients' views, never carrying customer data."""

import asyncio
from contextlib import asynccontextmanager
from typing import Literal

import psycopg
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core import settings
from ..core.observability import logger


async def notify(
    db: AsyncSession,
    venue_id: int,
    court_id: int = 0,
    kind: Literal["hold", "booking"] | None = None,
    user_id: int | None = None,
) -> None:
    # PostgreSQL sends a notification only when the business transaction commits.
    message = f"{venue_id},{court_id}"
    if kind:
        message += f":{kind}:{user_id or 0}"
    await db.execute(select(func.pg_notify("slotlock", message)))


class Changes:
    def __init__(self) -> None:
        self.listeners: set[asyncio.Queue[str]] = set()

    def publish(self, message: str) -> None:
        for queue in self.listeners:
            if queue.full():
                # A slow browser needs just one full refresh.
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait("0,0")
            else:
                queue.put_nowait(message)

    async def listen(self) -> None:
        uri = settings.DATABASE_URI.get_secret_value().replace(
            "postgresql+psycopg:", "postgresql:", 1
        )
        delay = 1
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    uri,
                    autocommit=True,
                    connect_timeout=settings.DB_TIMEOUT_SECONDS,
                ) as conn:
                    async with asyncio.timeout(settings.DB_TIMEOUT_SECONDS):
                        await conn.execute("LISTEN slotlock")
                    delay = 1
                    self.publish("0,0")
                    async for event in conn.notifies():
                        self.publish(event.payload)
            except (psycopg.Error, OSError) as exc:
                logger.warning(
                    "slotlock_listener_disconnected", error=type(exc).__name__
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)


@asynccontextmanager
async def changes_feed():
    feed = Changes()
    async with asyncio.TaskGroup() as tasks:
        listener = tasks.create_task(feed.listen())
        try:
            yield feed
        finally:
            listener.cancel()
