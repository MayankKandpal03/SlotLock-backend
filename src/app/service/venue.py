from datetime import UTC, datetime

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.errors import (
    ConflictError,
    ForbiddenError,
    InvalidInputError,
    NotFoundError,
)
from ..infra.realtime import notify
from ..model import (
    Booking,
    Closure,
    Court,
    HoldReceipt,
    User,
    UserRole,
    Venue,
    VenueStaff,
)
from ..schema.common import PageRequest
from ..schema.venue import (
    ClosureRequest,
    CourtRequest,
    CourtResponse,
    StaffInvitation,
    StaffMember,
    VenueDetail,
    VenuePage,
    VenueRequest,
    VenueResponse,
)
from .pagination import paginate


async def _save(
    db: AsyncSession, row: Venue | Court | VenueStaff, conflict: str
) -> None:
    db.add(row)
    try:
        await db.flush()
        await notify(db, row.id if isinstance(row, Venue) else row.venue_id)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise ConflictError(conflict) from exc
        raise


async def get_venue(db: AsyncSession, venue_id: int, *, lock: bool = False) -> Venue:
    venue = await db.get(Venue, venue_id, with_for_update=lock, populate_existing=lock)
    if venue is None or venue.archived_at is not None:
        raise NotFoundError()
    return venue


async def court_and_venue(db: AsyncSession, court_id: int) -> tuple[Court, Venue]:
    query = (
        select(Court, Venue)
        .join(Venue, Venue.id == Court.venue_id)
        .where(
            Court.id == court_id,
            Venue.archived_at.is_(None),
            Court.archived_at.is_(None),
        )
    )
    row = (await db.execute(query)).one_or_none()
    if row is None:
        raise NotFoundError()
    return row.Court, row.Venue


async def lock_court(db: AsyncSession, court_id: int) -> tuple[Court, Venue]:
    """Lock parent first, then one court. Venue-wide changes take an exclusive parent lock."""
    venue = await db.scalar(
        select(Venue)
        .join(Court)
        .where(
            Court.id == court_id,
            Venue.archived_at.is_(None),
            Court.archived_at.is_(None),
        )
        .with_for_update(read=True, of=Venue)
        .execution_options(populate_existing=True)
    )
    if venue is None:
        raise NotFoundError()
    court = await db.get(Court, court_id, with_for_update=True, populate_existing=True)
    if court is None or court.venue_id != venue.id or court.archived_at is not None:
        raise NotFoundError()
    return court, venue


def staff_venues(user_id: int):
    return select(VenueStaff.venue_id).where(
        VenueStaff.user_id == user_id, VenueStaff.accepted_at.is_not(None)
    )


async def require_management(
    db: AsyncSession, venue: Venue, user: User, *, owner_only: bool = False
) -> None:
    if user.role == UserRole.OWNER and venue.owner_id == user.id:
        return
    if (
        not owner_only
        and user.role == UserRole.STAFF
        and await db.scalar(staff_venues(user.id)) == venue.id
    ):
        return
    raise ForbiddenError()


async def create_venue(db: AsyncSession, user: User, data: VenueRequest) -> Venue:
    if user.role != UserRole.OWNER:
        raise ForbiddenError()
    venue = Venue(owner_id=user.id, timezone="Asia/Kolkata", **data.model_dump())
    await _save(db, venue, "Venue already exists")
    return venue


async def list_venues(
    db: AsyncSession, page: PageRequest, owner_id: int | None = None
) -> VenuePage:
    query = select(Venue).where(Venue.archived_at.is_(None))
    if owner_id is not None:
        query = query.where(Venue.owner_id == owner_id)
    rows, cursor = await paginate(db, query, Venue, page)
    return VenuePage(
        items=[VenueResponse.model_validate(row) for row in rows], next_cursor=cursor
    )


async def venue_detail(
    db: AsyncSession, venue_id: int, user: User, history: bool
) -> VenueDetail:
    query = select(Court).where(Court.venue_id == venue_id).order_by(Court.id)
    if history:
        venue = await db.get(Venue, venue_id)
        if venue is None:
            raise NotFoundError()
        if (
            venue.owner_id != user.id
            and await db.scalar(staff_venues(user.id)) != venue_id
        ):
            personal = select(Booking.court_id).where(
                Booking.user_id == user.id, Booking.venue_id == venue_id
            )
            query = query.where(Court.id.in_(personal))
            if await db.scalar(personal.limit(1)) is None:
                raise NotFoundError()
    else:
        venue = await get_venue(db, venue_id)
        query = query.where(Court.archived_at.is_(None))
    courts = await db.scalars(query)
    return VenueDetail(
        **VenueResponse.model_validate(venue).model_dump(),
        courts=[CourtResponse.model_validate(court) for court in courts],
    )


async def create_court(
    db: AsyncSession, user: User, venue_id: int, data: CourtRequest
) -> Court:
    venue = await get_venue(db, venue_id, lock=True)
    await require_management(db, venue, user, owner_only=True)
    court = Court(venue_id=venue.id, **data.model_dump())
    await _save(db, court, "Court name already in use at this venue")
    return court


async def invite_staff(
    db: AsyncSession, user: User, venue_id: int, user_id: int
) -> VenueStaff:
    venue = await get_venue(db, venue_id, lock=True)
    await require_management(db, venue, user, owner_only=True)
    candidate = await db.get(User, user_id)
    if not candidate or not candidate.is_active:
        raise NotFoundError()
    if candidate.role != UserRole.USER:
        raise ConflictError("Only a customer can accept a staff invitation")
    invitation = VenueStaff(venue_id=venue_id, user_id=user_id)
    await _save(db, invitation, "Staff invitation already exists")
    return invitation


async def staff_invitations(db: AsyncSession, user: User) -> list[StaffInvitation]:
    rows = await db.execute(
        select(VenueStaff.venue_id, Venue.name, Venue.address)
        .join(Venue, Venue.id == VenueStaff.venue_id)
        .where(
            VenueStaff.user_id == user.id,
            VenueStaff.accepted_at.is_(None),
            Venue.archived_at.is_(None),
        )
        .order_by(Venue.name, Venue.id)
    )
    return [StaffInvitation.model_validate(row) for row in rows]


async def _lock_invitation(
    db: AsyncSession, user: User, venue_id: int
) -> tuple[User, VenueStaff]:
    await get_venue(db, venue_id, lock=True)
    # Lock the user first so invites at different venues cannot both be accepted.
    account = await db.get(User, user.id, with_for_update=True, populate_existing=True)
    if not account or not account.is_active or account.role != UserRole.USER:
        raise ForbiddenError()
    invitation = await db.get(VenueStaff, (venue_id, user.id), with_for_update=True)
    if not invitation or invitation.accepted_at:
        raise NotFoundError()
    return account, invitation


async def accept_staff(db: AsyncSession, user: User, venue_id: int) -> VenueStaff:
    account, invitation = await _lock_invitation(db, user, venue_id)
    invitation.accepted_at = datetime.now(UTC)
    account.role = UserRole.STAFF
    await _save(db, invitation, "Staff already assigned")
    return invitation


async def reject_staff(db: AsyncSession, user: User, venue_id: int) -> None:
    _, invitation = await _lock_invitation(db, user, venue_id)
    await db.delete(invitation)
    await notify(db, venue_id)
    await db.commit()


async def remove_staff(
    db: AsyncSession, user: User, venue_id: int, user_id: int
) -> None:
    venue = await get_venue(db, venue_id, lock=True)
    await require_management(db, venue, user, owner_only=True)
    # FOR NO KEY UPDATE serializes role changes while a cancellation saves its user FK.
    account = await db.get(
        User, user_id, with_for_update={"key_share": True}, populate_existing=True
    )
    membership = await db.get(VenueStaff, (venue_id, user_id), with_for_update=True)
    if not account or not membership:
        raise NotFoundError()
    if membership.accepted_at is not None and account.role == UserRole.STAFF:
        account.role = UserRole.USER
    await db.delete(membership)
    await notify(db, venue_id)
    await db.commit()


async def staff_directory(
    db: AsyncSession, user: User, venue_id: int
) -> list[StaffMember]:
    venue = await get_venue(db, venue_id)
    await require_management(db, venue, user, owner_only=True)
    rows = await db.execute(
        select(VenueStaff, User.username)
        .join(User, User.id == VenueStaff.user_id)
        .where(VenueStaff.venue_id == venue_id)
        .order_by(User.username)
    )
    return [
        StaffMember(
            venue_id=venue_id,
            user_id=m.user_id,
            username=name,
            accepted_at=m.accepted_at,
        )
        for m, name in rows
    ]


async def owner_target(
    db: AsyncSession, user: User, venue_id: int, court_id: int | None
) -> Venue | Court:
    venue = await get_venue(db, venue_id, lock=True)
    await require_management(db, venue, user, owner_only=True)
    if court_id is None:
        return venue
    court = await db.get(Court, court_id, with_for_update=True)
    if court is None or court.venue_id != venue_id or court.archived_at is not None:
        raise NotFoundError()
    return court


async def archive(
    db: AsyncSession, user: User, venue_id: int, court_id: int | None = None
) -> None:
    target = await owner_target(db, user, venue_id, court_id)
    # Holds and confirmations acquire a shared lock on the same venue first.
    now = await db.scalar(select(func.clock_timestamp()))
    holds = select(HoldReceipt.id).where(
        HoldReceipt.venue_id == venue_id, HoldReceipt.expires_at > now
    )
    bookings = select(Booking.id).where(
        Booking.venue_id == venue_id,
        Booking.status == "CONFIRMED",
        func.upper(Booking.during) > now,
    )
    if court_id is not None:
        holds = holds.where(HoldReceipt.court_id == court_id)
        bookings = bookings.where(Booking.court_id == court_id)
    if await db.scalar(holds.limit(1)) or await db.scalar(bookings.limit(1)):
        raise ConflictError(
            "An active hold or an ongoing or future booking prevents deletion"
        )
    target.archived_at = now
    cleanup = delete(Closure).where(Closure.venue_id == venue_id)
    if court_id is None:
        accepted = select(VenueStaff.user_id).where(
            VenueStaff.venue_id == venue_id, VenueStaff.accepted_at.is_not(None)
        )
        await db.execute(
            update(User)
            .where(User.id.in_(accepted), User.role == UserRole.STAFF)
            .values(role=UserRole.USER)
        )
        await db.execute(delete(VenueStaff).where(VenueStaff.venue_id == venue_id))
        await db.execute(
            update(Court)
            .where(Court.venue_id == venue_id, Court.archived_at.is_(None))
            .values(archived_at=now)
        )
    else:
        cleanup = cleanup.where(Closure.court_id == court_id)
    await db.execute(cleanup)
    await notify(db, venue_id)
    await db.commit()


async def closures(db: AsyncSession, user: User, venue_id: int) -> list[Closure]:
    venue = await get_venue(db, venue_id)
    await require_management(db, venue, user, owner_only=True)
    # An old year-9999 deadline can overflow when PostgreSQL renders it in IST.
    await db.execute(text("SET LOCAL TIME ZONE 'UTC'"))
    return list(
        await db.scalars(
            select(Closure)
            .where(
                Closure.venue_id == venue_id,
                or_(Closure.end.is_(None), Closure.end > func.statement_timestamp()),
            )
            .order_by(Closure.start, Closure.id)
        )
    )


async def pause(
    db: AsyncSession, user: User, venue_id: int, data: ClosureRequest
) -> Closure:
    await owner_target(db, user, venue_id, data.court_id)
    if data.end and data.end <= await db.scalar(select(func.clock_timestamp())):
        raise InvalidInputError("Choose an end time in the future")
    if await db.scalar(
        select(Closure.id).where(
            Closure.venue_id == venue_id,
            Closure.court_id == data.court_id,
            Closure.start == data.start,
            Closure.end == data.end,
        )
    ):
        raise ConflictError("Bookings are already paused for this selection")
    closure = Closure(venue_id=venue_id, **data.model_dump())
    db.add(closure)
    await notify(db, venue_id)
    await db.commit()
    return closure


async def resume(db: AsyncSession, user: User, venue_id: int, closure_id: int) -> None:
    await owner_target(db, user, venue_id, None)
    removed = await db.scalar(
        delete(Closure)
        .where(Closure.id == closure_id, Closure.venue_id == venue_id)
        .returning(Closure.id)
    )
    if removed is None:
        raise NotFoundError()
    await notify(db, venue_id)
    await db.commit()


def matching_closures(court: Court, start: datetime, end: datetime):
    # Only the overlap matters. PostgreSQL ignores null bounds for indefinite pauses.
    return select(
        func.greatest(Closure.start, start).label("start"),
        func.least(Closure.end, end).label("end"),
    ).where(
        Closure.venue_id == court.venue_id,
        or_(Closure.court_id.is_(None), Closure.court_id == court.id),
        or_(Closure.start.is_(None), (Closure.start < end) & (Closure.end > start)),
    )
