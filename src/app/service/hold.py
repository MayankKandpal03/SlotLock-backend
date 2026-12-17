from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.errors import (
    ConflictError,
    ForbiddenError,
    HoldExpiredError,
    InvalidInputError,
)
from ..core.observability import holds, logger
from ..domain.rules import Facts, decide
from ..domain.slots import day_slots
from ..infra import holds as cache
from ..model import Booking, HoldReceipt, User, UserRole
from ..model.booking import slot_bounds
from ..schema.hold import HoldRequest, HoldResponse, Quote
from ..schema.rules import Policy
from .rules import load_rules
from .venue import court_and_venue, require_management


async def create_hold(
    db: AsyncSession, redis: Redis, user: User, data: HoldRequest
) -> HoldResponse:
    # Finish the identity read before waiting on Redis. The session keeps loaded attributes.
    await db.commit()
    redis_available = await cache.spend_token(redis, user.id)
    court, venue = await court_and_venue(db, data.court_id)
    if user.role != UserRole.USER:
        await require_management(db, venue, user)

    zone = ZoneInfo(venue.timezone)
    local_start = data.start.astimezone(zone)
    grid = day_slots(
        local_start.date(), zone, court.opens_at, court.closes_at, court.slot_minutes
    )
    if (data.start, data.end) not in grid or data.start <= datetime.now(UTC):
        raise InvalidInputError("Select a future slot from the court's day grid")

    rules = await load_rules(db, venue.id)
    decision = decide(
        Facts(local_start), Policy.model_validate(rules.body), rules.version
    )
    logger.info(
        "hold_pricing",
        court_id=court.id,
        rule_version=rules.version,
        reasons=decision.reasons,
    )
    during = Range(data.start, data.end)
    hold = HoldReceipt(
        id=uuid4(),
        is_personal=user.role == UserRole.USER,
        user_id=user.id,
        court_id=court.id,
        venue_id=venue.id,
        during=during,
        price_paise=decision.outcome,
        rule_version=rules.version,
        expires_at=min(
            data.start, datetime.now(UTC) + timedelta(seconds=cache.TTL_SECONDS)
        ),
    )
    # Release the read connection. Only the final check and receipt write share a transaction.
    await db.commit()
    acquired = redis_available and await cache.acquire(redis, hold)
    saved = False
    try:
        async with db.begin():
            # Read after acquisition so a previous holder cannot commit and release between steps.
            booked = await db.scalar(
                select(Booking.id)
                .where(
                    Booking.court_id == court.id,
                    Booking.status == "CONFIRMED",
                    Booking.during.overlaps(during),
                )
                .limit(1)
            )
            if booked is not None:
                raise ConflictError("Slot is booked")

            if hold.expires_at <= datetime.now(UTC):
                raise HoldExpiredError()
            db.add(hold)
            await db.flush()
            if hold.expires_at <= datetime.now(UTC):
                raise HoldExpiredError()
        saved = True
    finally:
        if acquired and not saved:
            await cache.release(redis, data.court_id, data.start, hold.id)
    holds.inc()
    return HoldResponse(
        hold_id=hold.id,
        expires_at=hold.expires_at,
        quote=Quote(
            price_paise=hold.price_paise,
            rule_version=hold.rule_version,
            reasons=list(decision.reasons),
        ),
    )


async def lock_hold(db: AsyncSession, hold_id: UUID) -> HoldReceipt:
    hold = await db.get(HoldReceipt, hold_id, with_for_update=True)
    if hold is None or hold.expires_at <= datetime.now(UTC):
        raise HoldExpiredError()
    return hold


async def release_hold(
    db: AsyncSession, redis: Redis, user: User, hold_id: UUID
) -> None:
    hold = await lock_hold(db, hold_id)
    if hold.user_id != user.id:
        raise ForbiddenError()
    await db.delete(hold)
    await db.commit()
    await cache.release(redis, hold.court_id, slot_bounds(hold.during)[0], hold_id)
