from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import settings
from .errors import UnavailableError

engine = create_async_engine(
    settings.DATABASE_URI.get_secret_value(),
    hide_parameters=True,
    pool_timeout=settings.DB_TIMEOUT_SECONDS,
    connect_args={
        "connect_timeout": settings.DB_TIMEOUT_SECONDS,
        "options": f"-c statement_timeout={settings.DB_TIMEOUT_SECONDS * 1000}",
    },
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine, class_=AsyncSession, expire_on_commit=False
)


async def get_db():
    try:
        async with AsyncSessionLocal() as session:
            yield session
    except (SQLAlchemyError, TimeoutError) as exc:
        # AsyncSession closes and rolls back uncommitted work on context exit.
        raise UnavailableError() from exc


class Base(DeclarativeBase):
    pass
