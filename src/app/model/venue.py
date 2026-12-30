from datetime import datetime, time

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..core.db import Base


class Venue(Base):
    __tablename__ = "venues"
    __table_args__ = (
        CheckConstraint("timezone = 'Asia/Kolkata'", name="venue_ist"),
        Index("ix_venues_page", "created_at", "id"),
        Index(
            "uq_owner_venue",
            "owner_id",
            "name",
            "address",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    name: Mapped[str] = mapped_column(String(100))
    address: Mapped[str] = mapped_column(String(300))
    timezone: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Court(Base):
    __tablename__ = "courts"
    __table_args__ = (
        Index(
            "uq_court_name",
            "venue_id",
            "name",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        UniqueConstraint("venue_id", "id", name="uq_venue_court"),
        CheckConstraint("slot_minutes BETWEEN 1 AND 1439", name="court_slot_length"),
        CheckConstraint("opens_at < closes_at", name="court_hours"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    name: Mapped[str] = mapped_column(String(100))
    sport: Mapped[str] = mapped_column(String(50))
    slot_minutes: Mapped[int]
    opens_at: Mapped[time]
    closes_at: Mapped[time]


class Closure(Base):
    __tablename__ = "closures"
    __table_args__ = (
        ForeignKeyConstraint(
            ["venue_id", "court_id"], ["courts.venue_id", "courts.id"]
        ),
        CheckConstraint(
            '(start IS NULL AND "end" IS NULL) OR (start IS NOT NULL AND "end" IS NOT NULL AND start < "end")',
            name="closure_bounds",
        ),
        Index("ix_closure_venue", "venue_id", "court_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"))
    court_id: Mapped[int | None]
    start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VenueStaff(Base):
    __tablename__ = "venue_staff"
    __table_args__ = (
        Index(
            "uq_staff_venue",
            "user_id",
            unique=True,
            postgresql_where=text("accepted_at IS NOT NULL"),
        ),
    )

    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Ruleset(Base):
    __tablename__ = "rulesets"
    __table_args__ = (CheckConstraint("version > 0", name="rules_version"),)

    venue_id: Mapped[int] = mapped_column(ForeignKey("venues.id"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    body: Mapped[dict] = mapped_column(JSONB)
    published_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
