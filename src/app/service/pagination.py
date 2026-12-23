from base64 import b64decode, urlsafe_b64encode

from sqlalchemy import tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.errors import InvalidInputError
from ..model import Booking, Venue
from ..schema.common import Cursor, PageRequest


async def paginate(
    db: AsyncSession, query, model: type[Venue] | type[Booking], page: PageRequest
):
    if page.cursor:
        try:
            cursor = Cursor.model_validate_json(
                b64decode(page.cursor, altchars=b"-_", validate=True)
            )
        except ValueError as exc:
            raise InvalidInputError("Invalid pagination cursor") from exc
        query = query.where(
            tuple_(model.created_at, model.id) < (cursor.created_at, cursor.id)
        )

    rows = list(
        await db.scalars(
            query.order_by(model.created_at.desc(), model.id.desc()).limit(
                page.limit + 1 # limit + 1 because the extra record avoids having to execute a separate query to check whether more records exist.
            )
        )
    )
    if len(rows) <= page.limit:
        return rows, None

    rows.pop()
    last = rows[-1]
    marker = Cursor(created_at=last.created_at, id=last.id).model_dump_json()
    return rows, urlsafe_b64encode(marker.encode()).decode()
