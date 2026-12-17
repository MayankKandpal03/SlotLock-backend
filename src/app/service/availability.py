from collections import Counter
from datetime import date
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.observability import logger
from ..domain.rules import Facts, decide
from ..domain.slots import day_slots
from ..infra.holds import held_starts
from ..model import Booking
from ..model.booking import slot_bounds
from ..schema.hold import Availability, SlotResponse, SlotStatus
from ..schema.rules import Policy
from .rules import load_rules
from .venue import court_and_venue


async def availability(
    db: AsyncSession, redis: Redis, court_id: int, day: date
) -> Availability:
    court, venue = await court_and_venue(db, court_id)
    rules = await load_rules(db, venue.id)
    policy = Policy.model_validate(rules.body)
    zone = ZoneInfo(venue.timezone)
    grid = day_slots(day, zone, court.opens_at, court.closes_at, court.slot_minutes)
    starts = [start for start, _ in grid]
    # Return the read connection before waiting on Redis.
    await db.commit()
    held = await held_starts(redis, court_id, starts)
    booked = []
    if grid:
        booked = [
            slot_bounds(span)
            for span in await db.scalars(
                select(Booking.during)
                .where(
                    Booking.court_id == court.id,
                    Booking.status == "CONFIRMED",
                    Booking.during.overlaps(Range(grid[0][0], grid[-1][1])),
                )
                .order_by(Booking.during)
            )
        ]

    index = 0
    slots = []
    reasons: Counter[str] = Counter()
    for start, end in grid:
        while index < len(booked) and booked[index][1] <= start:
            index += 1
        status: SlotStatus = "HELD" if start in held else "FREE"
        if index < len(booked) and booked[index][0] < end:
            status = "BOOKED"
        local_start = start.astimezone(zone)
        decision = decide(Facts(local_start), policy, rules.version)
        reasons.update(decision.reasons)
        slots.append(
            SlotResponse(
                start=local_start,
                end=end.astimezone(zone),
                status=status,
                price_paise=decision.outcome,
            )
        )
    logger.info(
        "grid_pricing",
        court_id=court_id,
        rule_version=rules.version,
        reasons=dict(reasons),
    )
    return Availability(
        court_id=court.id,
        date=day,
        timezone=venue.timezone,
        rule_version=rules.version,
        slots=slots,
    )
