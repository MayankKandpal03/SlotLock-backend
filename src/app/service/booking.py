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
from ..infra.realtime import notify
from ..model import Booking, HoldReceipt, IdempotencyKey, User, UserRole, Venue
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
from .venue import get_venue, lock_court, require_management, staff_venues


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
    if filters.mine:
        query = query.where(Booking.user_id == user.id)
    if filters.venue_id is not None:
        query = query.where(Booking.venue_id == filters.venue_id)
    if filters.court_id is not None:
        query = query.where(Booking.court_id == filters.court_id)
    if filters.status is not None:
        query = query.where(Booking.status == filters.status)
    if filters.date is not None:
        local_start = func.timezone(Venue.timezone, func.lower(Booking.during))
        query = query.where(cast(local_start, Date) == filters.date)
    if filters.period:
        end = func.upper(Booking.during)
        now = func.statement_timestamp()
        query = query.where(end > now if filters.period == "upcoming" else end <= now)
    rows, cursor = await paginate(
        db, query, Booking, filters, by_start=filters.period == "upcoming"
    )
    return BookingPage(
        items=[BookingResponse.model_validate(row) for row in rows], next_cursor=cursor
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


async def _replay(db: AsyncSession, user: User, saved: IdempotencyKey) -> dict:
    if saved.response_code == 409:
        raise ConflictError(saved.response_body["detail"])
    # Check current access, but don't reformat timestamps from older responses.
    await get_booking(db, user, saved.response_body["id"])
    return saved.response_body


async def _authorize_confirm(
    db: AsyncSession, user: User, hold: HoldReceipt, data: ConfirmRequest
) -> None:
    if hold.is_personal and hold.user_id == user.id:
        if data.channel != "app":
            raise ForbiddenError()
        return

    venue = await get_venue(db, hold.venue_id)
    await require_management(db, venue, user)
    if hold.is_personal:
        holder = await db.get(User, hold.user_id)
        if not holder or not holder.is_active or data.channel != "app":
            raise ForbiddenError()
    elif hold.user_id != user.id:
        raise ForbiddenError()
    elif data.channel == "app":
        raise InvalidInputError(
            "Choose call, whatsapp or walkin and supply the customer's name and phone"
        )


async def confirm(db: AsyncSession, user: User, key: str, data: ConfirmRequest) -> dict:
    request_hash, previous = await lock_key(
        db, user.id, key, "confirm", data.model_dump(mode="json")
    )
    if previous:
        return await _replay(db, user, previous)

    try:
        court_id = await db.scalar(
            select(HoldReceipt.court_id).where(HoldReceipt.id == data.hold_id)
        )
        if court_id is None:
            raise HoldExpiredError()
        await lock_court(db, court_id)
        hold = await lock_hold(db, data.hold_id)
    except HoldExpiredError as exc:
        used = await db.scalar(
            _visible_bookings(user).where(Booking.hold_id == data.hold_id)
        )
        if used is not None:
            raise ConflictError("Hold already confirmed") from exc
        raise
    await _authorize_confirm(db, user, hold, data)
    if hold.expires_at <= await db.scalar(select(func.clock_timestamp())):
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
    await notify(db, hold.venue_id, hold.court_id, "booking", hold.user_id)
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
        raise ConflictError(detail) from exc

    response = BookingResponse.model_validate(booking).model_dump(mode="json")
    await save_result(db, user.id, key, request_hash, 201, response)
    confirms.inc()
    return response


async def cancel(db: AsyncSession, user: User, key: str, booking_id: int) -> dict:
    request_hash, previous = await lock_key(
        db, user.id, key, "cancel", {"booking_id": booking_id}
    )
    if previous:
        return await _replay(db, user, previous)

    booking = await get_booking(db, user, booking_id, lock=True)
    # The booking lock may have waited past a staff removal.
    if user.role == UserRole.STAFF and booking.user_id != user.id:
        assigned = await db.scalar(staff_venues(user.id).with_for_update(read=True))
        if assigned != booking.venue_id:
            raise NotFoundError()
    if booking.status != "CONFIRMED":
        raise ConflictError("Booking is already cancelled")
    rules = await load_rules(db, booking.venue_id, booking.rule_version)
    now = await db.scalar(select(func.clock_timestamp()))
    if booking.start <= now:
        raise ConflictError("Booking has already started")

    decision = decide(
        Facts(booking.start, now, booking.price_paise),
        Policy.model_validate(rules.body),
        booking.rule_version,
    )
    await notify(db, booking.venue_id, booking.court_id, "booking", booking.user_id)
    booking.status = "CANCELLED"
    booking.cancelled_at = now
    booking.refund_paise = decision.outcome
    response = BookingResponse.model_validate(booking).model_dump(mode="json")
    await save_result(db, user.id, key, request_hash, 200, response)
    logger.info(
        "booking_cancelled",
        booking_id=booking_id,
        rule_version=decision.rule_version,
        reasons=decision.reasons,
    )
    return response
