from uuid import UUID

from fastapi import APIRouter, Request

from ..dependencies.auth import CurrentUser
from ..dependencies.db import DBSession
from ..schema.common import Id, LocalDate
from ..schema.hold import Availability, HoldRequest, HoldResponse
from ..service import availability, hold

router = APIRouter(tags=["Availability and holds"])


@router.get("/courts/{court_id}/availability")
async def day_grid(
    db: DBSession, user: CurrentUser, request: Request, court_id: Id, date: LocalDate
) -> Availability:
    """Local calendar date (YYYY-MM-DD). The grid includes elapsed slots."""
    return await availability.availability(db, request.app.state.redis, court_id, date)


@router.post("/holds", status_code=201)
async def create_hold(
    db: DBSession, user: CurrentUser, request: Request, data: HoldRequest
) -> HoldResponse:
    """Reserve one future grid slot for up to five minutes."""
    return await hold.create_hold(db, request.app.state.redis, user, data)


@router.delete("/holds/{hold_id}", status_code=204)
async def release_hold(
    db: DBSession, user: CurrentUser, request: Request, hold_id: UUID
) -> None:
    await hold.release_hold(db, request.app.state.redis, user, hold_id)
