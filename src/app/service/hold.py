from datetime import timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import func, select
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
from ..infra.holds import TTL_SECONDS, spend_token
from ..infra.realtime import notify
from ..model import Booking, HoldReceipt, User, UserRole
from ..model.booking import slot_bounds
from ..schema.hold import ActiveHold, HoldRequest, HoldResponse, Quote
from ..schema.rules import Policy
from .rules import load_rules
from .venue import lock_court, matching_closures, require_management


async def create_hold(
    db: AsyncSession, redis: Redis, user: User, data: HoldRequest
) -> HoldResponse:
    await db.commit()
    await spend_token(redis, user.id)
    async with db.begin():
        court, venue = await lock_court(db, data.court_id)
        # Serialize the single personal hold check even for different courts.
        account = await db.get(
            User, user.id, with_for_update={"key_share": True}, populate_existing=True
        )
        if account is None or not account.is_active:
            raise ForbiddenError()
        personal = account.role == UserRole.USER
        if not personal:
            await require_management(db, venue, account)

        zone = ZoneInfo(venue.timezone)
        local_start = data.start.astimezone(zone)
        grid = day_slots(
            local_start.date(),
            zone,
            court.opens_at,
            court.closes_at,
            court.slot_minutes,
        )
        now = await db.scalar(select(func.clock_timestamp()))
        if (data.start, data.end) not in grid or data.start <= now:
            raise InvalidInputError("Select a future slot from the court's day grid")
        during = Range(data.start, data.end)
        if await db.scalar(matching_closures(court, data.start, data.end).limit(1)):
            raise ConflictError("Bookings are paused for this time")
        if (
            await db.scalar(
                select(Booking.id)
                .where(
                    Booking.court_id == court.id,
                    Booking.status == "CONFIRMED",
                    Booking.during.overlaps(during),
                )
                .limit(1)
            )
            is not None
        ):
            raise ConflictError("Slot is booked")
        active = select(HoldReceipt.id).where(HoldReceipt.expires_at > now).limit(1)
        if (
            await db.scalar(
                active.where(
                    HoldReceipt.court_id == court.id,
                    HoldReceipt.during.overlaps(during),
                )
            )
            is not None
        ):
            raise ConflictError("Slot is held")
        if (
            personal
            and await db.scalar(
                active.where(HoldReceipt.user_id == account.id, HoldReceipt.is_personal)
            )
            is not None
        ):
            raise ConflictError(
                "Finish or release your existing reservation before holding another slot"
            )

        rules = await load_rules(db, venue.id)
        decision = decide(
            Facts(local_start, court_id=court.id),
            Policy.model_validate(rules.body),
            rules.version,
        )
        hold = HoldReceipt(
            id=uuid4(),
            is_personal=personal,
            user_id=account.id,
            court_id=court.id,
            venue_id=venue.id,
            during=during,
            price_paise=decision.outcome,
            rule_version=rules.version,
            expires_at=min(data.start, now + timedelta(seconds=TTL_SECONDS)),
        )
        db.add(hold)
        await db.flush()
        await notify(db, venue.id, court.id, "hold", user.id)
        if hold.expires_at <= await db.scalar(select(func.clock_timestamp())):
            raise HoldExpiredError()
    logger.info(
        "hold_pricing",
        court_id=court.id,
        rule_version=rules.version,
        reasons=decision.reasons,
    )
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
    if hold is None or hold.expires_at <= await db.scalar(
        select(func.clock_timestamp())
    ):
        raise HoldExpiredError()
    return hold


async def release_hold(db: AsyncSession, user: User, hold_id: UUID) -> None:
    hold = await lock_hold(db, hold_id)
    if hold.user_id != user.id:
        raise ForbiddenError()
    await db.delete(hold)
    await notify(db, hold.venue_id, hold.court_id, "hold", user.id)
    await db.commit()


async def active_holds(db: AsyncSession, user: User) -> list[ActiveHold]:
    rows = await db.scalars(
        select(HoldReceipt)
        .where(
            HoldReceipt.user_id == user.id,
            HoldReceipt.expires_at > func.statement_timestamp(),
        )
        .order_by(HoldReceipt.expires_at)
    )
    return [
        ActiveHold(
            hold_id=h.id,
            venue_id=h.venue_id,
            court_id=h.court_id,
            personal=h.is_personal,
            expires_at=h.expires_at,
            start=slot_bounds(h.during)[0],
            end=slot_bounds(h.during)[1],
            quote=Quote(
                price_paise=h.price_paise, rule_version=h.rule_version, reasons=[]
            ),
        )
        for h in rows
    ]
