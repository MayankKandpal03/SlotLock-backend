from __future__ import annotations

from datetime import datetime
from uuid import UUID

from app.core.db import Base
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column


class AccountStatusEvent(Base):
    """One suspension or reinstatement, identified by its resulting account status."""

    __tablename__ = "account_status_events"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'suspended')", name="ck_account_status_events_status"
        ),
        # Require a reason containing at least one non-whitespace character.
        CheckConstraint(
            r"reason ~ '[^\u0009-\u000D\u001C-\u0020\u0085\u00A0\u1680"
            r"\u2000-\u200A\u2028\u2029\u202F\u205F\u3000]'",
            name="ck_account_status_events_reason",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    request_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
