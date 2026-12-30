from typing import Annotated

from fastapi import APIRouter, Header, Query
from fastapi.responses import JSONResponse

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


@router.post("/confirm", status_code=201, response_model=BookingResponse)
async def confirm(
    db: DBSession, user: CurrentUser, key: Key, data: ConfirmRequest
) -> JSONResponse:
    """Customers use app. Managers use call, whatsapp or walkin with a name and phone."""
    return JSONResponse(await booking.confirm(db, user, key, data), status_code=201)


@router.get("/bookings")
async def list_bookings(
    db: DBSession, user: CurrentUser, filters: Annotated[BookingFilters, Query()]
) -> BookingPage:
    """Use mine for personal bookings. Upcoming includes ongoing bookings, earliest start first. Use IST dates and reuse filters with next_cursor."""
    return await booking.list_bookings(db, user, filters)


@router.get("/bookings/{booking_id}")
async def get_booking(
    db: DBSession, user: CurrentUser, booking_id: Id
) -> BookingResponse:
    return BookingResponse.model_validate(
        await booking.get_booking(db, user, booking_id)
    )


@router.post("/bookings/{booking_id}/cancel", response_model=BookingResponse)
async def cancel(
    db: DBSession, user: CurrentUser, booking_id: Id, key: Key
) -> JSONResponse:
    """Calculate the refund using the original version. No funds are transferred."""
    return JSONResponse(await booking.cancel(db, user, key, booking_id))
