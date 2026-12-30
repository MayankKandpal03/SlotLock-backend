from collections import Counter
from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy import CompoundSelect, func, null, select, union_all
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.observability import logger
from ..domain.rules import Facts, decide
from ..domain.slots import day_slots
from ..model import Booking, HoldReceipt
from ..model.booking import slot_bounds
from ..schema.hold import Availability, SlotResponse, SlotStatus
from ..schema.rules import Policy
from .rules import load_rules
from .venue import court_and_venue, matching_closures


async def availability(db: AsyncSession, court_id: int, day: date) -> Availability:
    court, venue = await court_and_venue(db, court_id)
    rules = await load_rules(db, venue.id)
    policy = Policy.model_validate(rules.body)
    zone = ZoneInfo(venue.timezone)
    grid = day_slots(day, zone, court.opens_at, court.closes_at, court.slot_minutes)
    held = {}
    booked = []
    closed = []
    if grid:
        span = Range(grid[0][0], grid[-1][1])
        closed = list(
            await db.execute(matching_closures(court, grid[0][0], grid[-1][1]))
        )
        # One statement snapshot prevents a disappearing hold during confirmation.
        query: CompoundSelect = union_all(
            select(Booking.during, null()).where(
                Booking.court_id == court_id,
                Booking.status == "CONFIRMED",
                Booking.during.overlaps(span),
            ),
            select(HoldReceipt.during, HoldReceipt.expires_at).where(
                HoldReceipt.court_id == court_id,
                HoldReceipt.expires_at > func.statement_timestamp(),
                HoldReceipt.during.overlaps(span),
            ),
        )
        for interval, deadline in await db.execute(query):
            bounds = slot_bounds(interval)
            if deadline is None:
                booked.append(bounds)
            else:
                held[bounds[0]] = deadline
        booked.sort()

    index = 0
    slots = []
    reasons: Counter[str] = Counter()
    for start, end in grid:
        while index < len(booked) and booked[index][1] <= start:
            index += 1
        status: SlotStatus = "HELD" if start in held else "FREE"
        if status == "FREE" and any(a < end and b > start for a, b in closed):
            status = "CLOSED"
        if index < len(booked) and booked[index][0] < end:
            status = "BOOKED"
        local_start = start.astimezone(zone)
        decision = decide(Facts(local_start, court_id=court.id), policy, rules.version)
        reasons.update(decision.reasons)
        slots.append(
            SlotResponse(
                start=local_start,
                end=end.astimezone(zone),
                status=status,
                held_until=held.get(start) if status == "HELD" else None,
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
