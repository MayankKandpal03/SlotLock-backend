from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.errors import (
    ConflictError,
    ForbiddenError,
    InvalidInputError,
    NotFoundError,
)
from ..model import Court, User, UserRole, Venue, VenueStaff
from ..schema.common import PageRequest
from ..schema.venue import (
    CourtRequest,
    CourtResponse,
    VenueDetail,
    VenuePage,
    VenueRequest,
    VenueResponse,
)
from .pagination import paginate


async def _save(db: AsyncSession, row, conflict: str) -> None:
    db.add(row)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise ConflictError(conflict) from exc
        raise


async def get_venue(db: AsyncSession, venue_id: int) -> Venue:
    venue = await db.get(Venue, venue_id)
    if venue is None:
        raise NotFoundError()
    return venue


async def court_and_venue(db: AsyncSession, court_id: int) -> tuple[Court, Venue]:
    query = (
        select(Court, Venue)
        .join(Venue, Venue.id == Court.venue_id)
        .where(Court.id == court_id)
    )
    row = (await db.execute(query)).one_or_none()
    if row is None:
        raise NotFoundError()
    return row.Court, row.Venue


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
    # Local-date booking filters also evaluate this name in PostgreSQL.
    supported = await db.scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = :zone)"),
        {"zone": data.timezone},
    )
    if not supported:
        raise InvalidInputError("Time zone unavailable in this database")
    venue = Venue(owner_id=user.id, **data.model_dump())
    await _save(db, venue, "Venue already exists")
    return venue


async def list_venues(db: AsyncSession, page: PageRequest) -> VenuePage:
    rows, cursor = await paginate(db, select(Venue), Venue, page)
    return VenuePage(
        items=[VenueResponse.model_validate(row) for row in rows], next_cursor=cursor
    )


async def venue_detail(db: AsyncSession, venue_id: int) -> VenueDetail:
    venue = await get_venue(db, venue_id)
    courts = await db.scalars(
        select(Court).where(Court.venue_id == venue.id).order_by(Court.id)
    )
    return VenueDetail(
        **VenueResponse.model_validate(venue).model_dump(),
        courts=[CourtResponse.model_validate(court) for court in courts],
    )


async def create_court(
    db: AsyncSession, user: User, venue_id: int, data: CourtRequest
) -> Court:
    venue = await get_venue(db, venue_id)
    await require_management(db, venue, user, owner_only=True)
    court = Court(venue_id=venue.id, **data.model_dump())
    await _save(db, court, "Court name already in use at this venue")
    return court


async def invite_staff(
    db: AsyncSession, user: User, venue_id: int, user_id: int
) -> VenueStaff:
    venue = await get_venue(db, venue_id)
    await require_management(db, venue, user, owner_only=True)
    candidate = await db.get(User, user_id)
    if not candidate or not candidate.is_active:
        raise NotFoundError()
    if candidate.role != UserRole.USER:
        raise ConflictError("Only a customer can accept a staff invitation")
    invitation = VenueStaff(venue_id=venue_id, user_id=user_id)
    await _save(db, invitation, "Staff invitation already exists")
    return invitation


async def accept_staff(db: AsyncSession, user: User, venue_id: int) -> VenueStaff:
    # Lock the user first so invites at different venues cannot both be accepted.
    account = await db.get(User, user.id, with_for_update=True, populate_existing=True)
    if not account or not account.is_active or account.role != UserRole.USER:
        raise ForbiddenError()
    invitation = await db.get(VenueStaff, (venue_id, user.id), with_for_update=True)
    if not invitation or invitation.accepted_at:
        raise NotFoundError()
    invitation.accepted_at = datetime.now(UTC)
    account.role = UserRole.STAFF
    await _save(db, invitation, "Staff already assigned")
    return invitation


async def remove_staff(
    db: AsyncSession, user: User, venue_id: int, user_id: int
) -> None:
    venue = await get_venue(db, venue_id)
    await require_management(db, venue, user, owner_only=True)
    # Use the same lock order as acceptance. Withdrawing a pending invite must
    # never change an account's role at another venue.
    account = await db.get(User, user_id, with_for_update=True, populate_existing=True)
    membership = await db.get(VenueStaff, (venue_id, user_id), with_for_update=True)
    if not account or not membership:
        raise NotFoundError()
    if membership.accepted_at is not None and account.role == UserRole.STAFF:
        account.role = UserRole.USER
    await db.delete(membership)
    await db.commit()
