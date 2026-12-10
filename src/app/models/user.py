from __future__ import annotations

from datetime import datetime

from app.core.db import Base
from sqlalchemy import CheckConstraint, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        # Match Python's str.strip() whitespace even under PostgreSQL's C locale.
        CheckConstraint(
            r"name ~ '[^\u0009-\u000D\u001C-\u0020\u0085\u00A0\u1680"
            r"\u2000-\u200A\u2028\u2029\u202F\u205F\u3000]'",
            name="ck_users_name",
        ),
        CheckConstraint("age BETWEEN 1 AND 120", name="ck_users_age"),
        CheckConstraint("status IN ('active', 'suspended')", name="ck_users_status"),
        CheckConstraint(
            "email <> '' AND email = lower(btrim(email))",
            name="ck_users_email_normalized",
        ),
        CheckConstraint(
            "phone_number ~ '^[+][1-9][0-9]{1,14}$'",
            name="ck_users_phone_number_e164",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    age: Mapped[int] = mapped_column(Integer, nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    phone_number: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="active"
    )
    gender: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
