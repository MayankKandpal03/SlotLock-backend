from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query

from ..dependencies.auth import CurrentUser, require_roles
from ..dependencies.db import DBSession
from ..model import User, UserRole
from ..schema.common import Id
from ..schema.rules import RulesResponse
from ..schema.venue import (
    ClosureRequest,
    ClosureResponse,
    CourtRequest,
    CourtResponse,
    StaffInvitation,
    StaffMember,
    StaffRequest,
    StaffResponse,
    VenueDetail,
    VenueFilters,
    VenuePage,
    VenueRequest,
    VenueResponse,
)
from ..service import rules, venue

router = APIRouter(prefix="/venues", tags=["Venues"])
Owner = Annotated[User, Depends(require_roles(UserRole.OWNER))]
Manager = Annotated[User, Depends(require_roles(UserRole.OWNER, UserRole.STAFF))]
Customer = Annotated[User, Depends(require_roles(UserRole.USER))]

EXAMPLE = """pricing:
  base_paise: 80000
  peak: {days: [fri, sat, sun], from: "18:00", to: "22:00", multiplier: 1.5}
cancellation:
  refund_tiers:
    - {hours_before: 24, refund_pct: 100}
    - {hours_before: 6, refund_pct: 50}
    - {hours_before: 0, refund_pct: 0}
"""


@router.post("", status_code=201)
async def create_venue(db: DBSession, user: Owner, data: VenueRequest) -> VenueResponse:
    return VenueResponse.model_validate(await venue.create_venue(db, user, data))


@router.get("")
async def list_venues(
    db: DBSession, user: CurrentUser, page: Annotated[VenueFilters, Query()]
) -> VenuePage:
    return await venue.list_venues(db, page, user.id if page.mine else None)


@router.get("/{venue_id}")
async def venue_detail(
    db: DBSession, user: CurrentUser, venue_id: Id, history: bool = False
) -> VenueDetail:
    return await venue.venue_detail(db, venue_id, user, history)


@router.post("/{venue_id}/courts", status_code=201)
async def create_court(
    db: DBSession, user: Owner, venue_id: Id, data: CourtRequest
) -> CourtResponse:
    return CourtResponse.model_validate(
        await venue.create_court(db, user, venue_id, data)
    )


@router.post("/{venue_id}/staff", status_code=201)
async def invite_staff(
    db: DBSession, user: Owner, venue_id: Id, data: StaffRequest
) -> StaffResponse:
    return StaffResponse.model_validate(
        await venue.invite_staff(db, user, venue_id, data.user_id)
    )


@router.get("/staff/invitations")
async def staff_invitations(db: DBSession, user: Customer) -> list[StaffInvitation]:
    return await venue.staff_invitations(db, user)


@router.post("/{venue_id}/staff/reject", status_code=204)
async def reject_staff(db: DBSession, user: Customer, venue_id: Id) -> None:
    await venue.reject_staff(db, user, venue_id)


@router.post("/{venue_id}/staff/accept")
async def accept_staff(db: DBSession, user: Customer, venue_id: Id) -> StaffResponse:
    return StaffResponse.model_validate(await venue.accept_staff(db, user, venue_id))


@router.get("/{venue_id}/rules", tags=["Rules"])
async def read_rules(
    db: DBSession, user: Manager, venue_id: Id, version: Id | None = None
) -> RulesResponse:
    return RulesResponse.model_validate(
        await rules.read_rules(db, user, venue_id, version)
    )


@router.post("/{venue_id}/rules", status_code=201, tags=["Rules"])
async def publish_rules(
    db: DBSession,
    user: Owner,
    venue_id: Id,
    source: Annotated[
        str,
        Body(
            media_type="application/yaml",
            min_length=1,
            max_length=16384,
            examples=[EXAMPLE],
        ),
    ],
) -> RulesResponse:
    """Publish raw YAML. Omit version to allocate the next version automatically."""
    return RulesResponse.model_validate(
        await rules.publish_rules(db, user, venue_id, source)
    )


@router.delete("/{venue_id}/staff/{user_id}", status_code=204)
async def remove_staff(db: DBSession, user: Owner, venue_id: Id, user_id: Id) -> None:
    """Withdraw an invitation or end staff access at this venue."""
    await venue.remove_staff(db, user, venue_id, user_id)


@router.get("/{venue_id}/staff")
async def list_staff(db: DBSession, user: Owner, venue_id: Id) -> list[StaffMember]:
    return await venue.staff_directory(db, user, venue_id)


@router.delete("/{venue_id}", status_code=204)
async def archive_venue(db: DBSession, user: Owner, venue_id: Id) -> None:
    await venue.archive(db, user, venue_id)


@router.delete("/{venue_id}/courts/{court_id}", status_code=204)
async def archive_court(db: DBSession, user: Owner, venue_id: Id, court_id: Id) -> None:
    await venue.archive(db, user, venue_id, court_id)


@router.get("/{venue_id}/closures")
async def list_closures(
    db: DBSession, user: Owner, venue_id: Id
) -> list[ClosureResponse]:
    return [
        ClosureResponse.model_validate(row)
        for row in await venue.closures(db, user, venue_id)
    ]


@router.post("/{venue_id}/closures", status_code=201)
async def pause(
    db: DBSession, user: Owner, venue_id: Id, data: ClosureRequest
) -> ClosureResponse:
    """For scheduled closures supply both offset timestamps and court_id (null for all courts). Omit both times to pause indefinitely."""
    return ClosureResponse.model_validate(await venue.pause(db, user, venue_id, data))


@router.delete("/{venue_id}/closures/{closure_id}", status_code=204)
async def resume(db: DBSession, user: Owner, venue_id: Id, closure_id: Id) -> None:
    await venue.resume(db, user, venue_id, closure_id)
