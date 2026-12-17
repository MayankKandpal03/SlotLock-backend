from typing import Annotated

from fastapi import APIRouter, Header, Query, Request

from ..dependencies.auth import CurrentUser
from ..dependencies.db import DBSession
from ..schema.booking import (
    BookingFilters,
    BookingPage,
    BookingResponse,
    ConfirmRequest,
)
from ..schema.common import Id
from ..service import booking

router = APIRouter(tags=["Bookings"])
Key = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$"),
]


@router.post("/confirm", status_code=201)
async def confirm(
    db: DBSession, user: CurrentUser, request: Request, key: Key, data: ConfirmRequest
) -> BookingResponse:
    """Customers use app. Managers use call, whatsapp or walkin with a name and phone."""
    return await booking.confirm(db, request.app.state.redis, user, key, data)


@router.get("/bookings")
async def list_bookings(
    db: DBSession, user: CurrentUser, filters: Annotated[BookingFilters, Query()]
) -> BookingPage:
    """Use the venue's local date. Reuse the same filters with next_cursor."""
    return await booking.list_bookings(db, user, filters)


@router.get("/bookings/{booking_id}")
async def get_booking(
    db: DBSession, user: CurrentUser, booking_id: Id
) -> BookingResponse:
    return BookingResponse.model_validate(
        await booking.get_booking(db, user, booking_id)
    )


@router.post("/bookings/{booking_id}/cancel")
async def cancel(
    db: DBSession, user: CurrentUser, booking_id: Id, key: Key
) -> BookingResponse:
    """Calculate the refund using the original version. No funds are transferred."""
    return await booking.cancel(db, user, key, booking_id)
