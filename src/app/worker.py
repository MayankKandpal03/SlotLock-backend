"""Remove expired hold receipts in small transactions. Invoke from a scheduler."""

import asyncio

from sqlalchemy import delete, func, select

from .core import AsyncSessionLocal, engine
from .core.observability import logger
from .model import HoldReceipt

BATCH_SIZE = 500


async def purge_expired_holds() -> int:
    expired = (
        select(HoldReceipt.id)
        .where(HoldReceipt.expires_at <= func.now())
        .order_by(HoldReceipt.expires_at)
        .limit(BATCH_SIZE)
        .with_for_update(skip_locked=True)
    )
    statement = (
        delete(HoldReceipt)
        .where(HoldReceipt.id.in_(expired))
        .returning(HoldReceipt.id)
        .execution_options(synchronize_session=False)
    )
    total = 0
    while True:
        async with AsyncSessionLocal.begin() as db:
            count = len((await db.scalars(statement)).all())
        total += count
        if count < BATCH_SIZE:
            return total


async def main() -> None:
    try:
        count = await purge_expired_holds()
        logger.info("purge_expired_holds", removed=count)
    except Exception as exc:
        logger.error("purge_expired_holds_failed", error=type(exc).__name__)
        raise SystemExit(1) from exc
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
