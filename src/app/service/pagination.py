from base64 import b64decode, urlsafe_b64encode

from sqlalchemy import func, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.errors import InvalidInputError
from ..model import Booking, Venue
from ..schema.common import Cursor, PageRequest, SlotCursor


async def paginate(
    db: AsyncSession,
    query,
    model: type[Venue] | type[Booking],
    page: PageRequest,
    *,
    by_start: bool = False,
):
    if page.cursor:
        try:
            raw = b64decode(page.cursor, altchars=b"-_", validate=True)
            if by_start:
                slot = SlotCursor.model_validate_json(raw)
                query = query.where(
                    tuple_(func.lower(Booking.during), Booking.id)
                    > (slot.start, slot.id)
                )
            else:
                cursor = Cursor.model_validate_json(raw)
                query = query.where(
                    tuple_(model.created_at, model.id) < (cursor.created_at, cursor.id)
                )
        except ValueError as exc:
            raise InvalidInputError("Invalid pagination cursor") from exc

    if by_start:
        query = query.order_by(func.lower(Booking.during), Booking.id)
    else:
        query = query.order_by(model.created_at.desc(), model.id.desc())
    # Read one extra row to detect whether another page exists.
    rows = list(await db.scalars(query.limit(page.limit + 1)))
    if len(rows) <= page.limit:
        return rows, None

    rows.pop()
    last = rows[-1]
    marker = (
        SlotCursor(start=last.start, id=last.id)
        if by_start
        else Cursor(created_at=last.created_at, id=last.id)
    ).model_dump_json()
    return rows, urlsafe_b64encode(marker.encode()).decode()
