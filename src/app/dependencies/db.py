from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.db import get_db

DBSession = Annotated[AsyncSession, Depends(get_db)]

__all__ = ["DBSession", "get_db"]
