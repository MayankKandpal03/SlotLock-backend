from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import Date, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.errors import (
    ConflictError,
    ForbiddenError,
    HoldExpiredError,
    InvalidInputError,
    NotFoundError,
)
from ..core.observability import confirms, logger
from ..domain.rules import Facts, decide
from ..infra.holds import release
from ..model import Booking, HoldReceipt, IdempotencyKey, User, UserRole, Venue
from ..model.booking import slot_bounds
from ..schema.booking import (
    BookingFilters,
    BookingPage,
    BookingResponse,
    ConfirmRequest,
)
from ..schema.rules import Policy
from .hold import lock_hold
from .idempotency import lock_key, save_result
from .pagination import paginate
from .rules import load_rules
from .venue import get_venue, require_management, staff_venues


def _visible_bookings(user: User):
    # Personal bookings stay accessible if the customer later accepts a staff role.
    scope = Booking.user_id == user.id
    if user.role == UserRole.OWNER:
        scope = or_(scope, Venue.owner_id == user.id)
    elif user.role == UserRole.STAFF:
        scope = or_(scope, Booking.venue_id.in_(staff_venues(user.id)))
    return select(Booking).join(Venue, Venue.id == Booking.venue_id).where(scope)


async def list_bookings(
    db: AsyncSession, user: User, filters: BookingFilters
) -> BookingPage:
    query = _visible_bookings(user)
    if filters.venue_id is not None:
        query = query.where(Booking.venue_id == filters.venue_id)
    if filters.court_id is not None:
        query = query.where(Booking.court_id == filters.court_id)
    if filters.status is not None:
        query = query.where(Booking.status == filters.status)
    if filters.date is not None:
        local_start = func.timezone(Venue.timezone, func.lower(Booking.during))
        query = query.where(cast(local_start, Date) == filters.date)
    rows, cursor = await paginate(db, query, Booking, filters)
    return BookingPage(
        items=[BookingResponse.from_booking(row) for row in rows], next_cursor=cursor
    )


async def get_booking(
    db: AsyncSession, user: User, booking_id: int, *, lock: bool = False
) -> Booking:
    query = _visible_bookings(user).where(Booking.id == booking_id)
    if lock:
        query = query.with_for_update(of=Booking)
    booking = await db.scalar(query)
    if booking is None:
        raise NotFoundError()
    return booking


async def _replay(
    db: AsyncSession, user: User, saved: IdempotencyKey
) -> BookingResponse:
    if saved.response_code == 409:
        raise ConflictError(saved.response_body["detail"])
    response = BookingResponse.model_validate(saved.response_body)
    await get_booking(db, user, response.id)
    return response


async def _authorize_confirm(
    db: AsyncSession, user: User, hold: HoldReceipt, data: ConfirmRequest
) -> None:
    if user.role == UserRole.USER:
        if hold.user_id != user.id or data.channel != "app":
            raise ForbiddenError()
        return

    venue = await get_venue(db, hold.venue_id)
    await require_management(db, venue, user)
    if hold.user_id != user.id:
        # A manager may complete a customer's hold only for the actual holder.
        holder = await db.get(User, hold.user_id)
        if (
            not holder
            or not holder.is_active
            or holder.role != UserRole.USER
            or data.channel != "app"
        ):
            raise ForbiddenError()
    elif data.channel == "app":
        raise InvalidInputError(
            "Choose call, whatsapp or walkin and supply the customer's name and phone"
        )


async def confirm(
    db: AsyncSession, redis: Redis, user: User, key: str, data: ConfirmRequest
) -> BookingResponse:
    request_hash, previous = await lock_key(
        db, user.id, key, "confirm", data.model_dump(mode="json")
    )
    if previous:
        return await _replay(db, user, previous)

    try:
        hold = await lock_hold(db, data.hold_id)
    except HoldExpiredError as exc:
        used = await db.scalar(
            _visible_bookings(user).where(Booking.hold_id == data.hold_id)
        )
        if used is not None:
            raise ConflictError("Hold already confirmed") from exc
        raise
    await _authorize_confirm(db, user, hold, data)
    start, _ = slot_bounds(hold.during)
    # Different outage receipts can target one slot. Order their inserts before
    # GiST checks. Two-int advisory locks are separate from bigint retry locks.
    await db.execute(
        select(
            func.pg_advisory_xact_lock(
                hold.court_id, func.hashtext(str(int(start.timestamp())))
            )
        )
    )
    if hold.expires_at <= datetime.now(UTC):
        raise HoldExpiredError()

    booking = Booking(
        hold_id=hold.id,
        venue_id=hold.venue_id,
        court_id=hold.court_id,
        user_id=hold.user_id if data.channel == "app" else None,
        customer_name=data.customer_name,
        customer_phone=data.customer_phone,
        during=hold.during,
        status="CONFIRMED",
        channel=data.channel,
        price_paise=hold.price_paise,
        rule_version=hold.rule_version,
        created_by=user.id,
    )
    await db.delete(hold)
    try:
        # A failed insert rolls back to the savepoint. Keep the receipt deletion
        # and the caller's key lock for a deterministic conflict on retry.
        async with db.begin_nested():
            db.add(booking)
            await db.flush()
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) != "23P01":
            raise
        detail = "Slot is already booked"
        await save_result(db, user.id, key, request_hash, 409, {"detail": detail})
        await release(redis, hold.court_id, start, hold.id)
        raise ConflictError(detail) from exc

    response = BookingResponse.from_booking(booking)
    await save_result(
        db, user.id, key, request_hash, 201, response.model_dump(mode="json")
    )
    confirms.inc()
    await release(redis, hold.court_id, start, hold.id)
    return response


async def cancel(
    db: AsyncSession, user: User, key: str, booking_id: int
) -> BookingResponse:
    request_hash, previous = await lock_key(
        db, user.id, key, "cancel", {"booking_id": booking_id}
    )
    if previous:
        return await _replay(db, user, previous)

    booking = await get_booking(db, user, booking_id, lock=True)
    if booking.status != "CONFIRMED":
        raise ConflictError("Booking is already cancelled")
    rules = await load_rules(db, booking.venue_id, booking.rule_version)
    now = datetime.now(UTC)
    start, _ = slot_bounds(booking.during)
    if start <= now:
        raise ConflictError("Booking has already started")

    decision = decide(
        Facts(start, now, booking.price_paise),
        Policy.model_validate(rules.body),
        booking.rule_version,
    )
    booking.status = "CANCELLED"
    booking.cancelled_at = now
    booking.refund_paise = decision.outcome
    response = BookingResponse.from_booking(booking)
    await save_result(
        db, user.id, key, request_hash, 200, response.model_dump(mode="json")
    )
    logger.info(
        "booking_cancelled",
        booking_id=booking_id,
        rule_version=decision.rule_version,
        reasons=decision.reasons,
    )
    return response
