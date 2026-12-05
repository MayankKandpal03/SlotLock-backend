from __future__ import annotations

from datetime import datetime

from app.core.db import Base
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column


class RefreshSession(Base):
    """One row per login, with a stable session ID across token rotations."""

    __tablename__ = "refresh_sessions"
    __table_args__ = (
        CheckConstraint("version >= 0", name="ck_refresh_sessions_version"),
        CheckConstraint("expires_at > created_at", name="ck_refresh_sessions_expiry"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    refresh_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
