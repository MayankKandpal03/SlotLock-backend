"""Initial migration

Revision ID: b5997fc8db01
Revises:
Create Date: 2026-12-06 04:44:26.047437

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b5997fc8db01"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # The pricing exclusion constraint uses GiST equality on integer columns.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("age", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("phone_number", sa.String(length=16), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("gender", sa.String(length=50), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "email <> '' AND email = lower(btrim(email))",
            name="ck_users_email_normalized",
        ),
        sa.CheckConstraint(
            "name ~ '[^\\u0009-\\u000D\\u001C-\\u0020\\u0085\\u00A0\\u1680\\u2000-\\u200A\\u2028\\u2029\\u202F\\u205F\\u3000]'",
            name="ck_users_name",
        ),
        sa.CheckConstraint(
            "phone_number ~ '^[+][1-9][0-9]{1,14}$'", name="ck_users_phone_number_e164"
        ),
        sa.CheckConstraint("age BETWEEN 1 AND 120", name="ck_users_age"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
        sa.UniqueConstraint("phone_number"),
    )
    op.create_table(
        "refresh_sessions",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("refresh_token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "expires_at > created_at", name="ck_refresh_sessions_expiry"
        ),
        sa.CheckConstraint("version >= 0", name="ck_refresh_sessions_version"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_refresh_sessions_expires_at"),
        "refresh_sessions",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_refresh_sessions_user_id"),
        "refresh_sessions",
        ["user_id"],
        unique=False,
    )
    op.create_table(
        "venues",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("address_line", sa.String(length=255), nullable=False),
        sa.Column("city", sa.String(length=100), nullable=False),
        sa.Column("phone_number", sa.String(length=16), nullable=False),
        sa.Column("additional_details", sa.Text(), nullable=True),
        sa.Column(
            "timezone",
            sa.String(length=64),
            server_default="Asia/Kolkata",
            nullable=False,
        ),
        sa.Column("opens_at", sa.Time(), nullable=False),
        sa.Column("closes_at", sa.Time(), nullable=False),
        sa.Column("default_slot_duration_minutes", sa.Integer(), nullable=False),
        sa.Column("base_price_paise", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "address_line ~ '[^\\u0009-\\u000D\\u001C-\\u0020\\u0085\\u00A0\\u1680\\u2000-\\u200A\\u2028\\u2029\\u202F\\u205F\\u3000]'",
            name="ck_venues_address_line",
        ),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_venues_name"),
        sa.CheckConstraint(
            "city ~ '[^\\u0009-\\u000D\\u001C-\\u0020\\u0085\\u00A0\\u1680\\u2000-\\u200A\\u2028\\u2029\\u202F\\u205F\\u3000]'",
            name="ck_venues_city",
        ),
        sa.CheckConstraint(
            "phone_number ~ '^[+][1-9][0-9]{1,14}$'", name="ck_venues_phone_number_e164"
        ),
        sa.CheckConstraint("base_price_paise >= 0", name="ck_venues_base_price"),
        sa.CheckConstraint(
            "default_slot_duration_minutes > 0", name="ck_venues_slot_duration"
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_venues_owner_id"), "venues", ["owner_id"], unique=False)
    op.create_table(
        "courts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("venue_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("max_players", sa.Integer(), nullable=False),
        sa.Column("slot_duration_minutes", sa.Integer(), nullable=True),
        sa.Column("base_price_paise", sa.Integer(), nullable=True),
        sa.CheckConstraint("btrim(name) <> ''", name="ck_courts_name"),
        sa.CheckConstraint("base_price_paise >= 0", name="ck_courts_base_price"),
        sa.CheckConstraint("max_players > 0", name="ck_courts_max_players"),
        sa.CheckConstraint("slot_duration_minutes > 0", name="ck_courts_slot_duration"),
        sa.ForeignKeyConstraint(["venue_id"], ["venues.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_courts_venue_id"), "courts", ["venue_id"], unique=False)
    op.create_table(
        "court_price_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("court_id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("start_minute", sa.Integer(), nullable=False),
        sa.Column("end_minute", sa.Integer(), nullable=False),
        sa.Column("price_paise", sa.Integer(), nullable=False),
        postgresql.ExcludeConstraint(
            (sa.column("court_id"), "="),
            (sa.column("weekday"), "="),
            (sa.text("int4range(start_minute, end_minute)"), "&&"),
            using="gist",
            name="ex_court_price_rules_no_overlap",
        ),
        sa.CheckConstraint(
            "0 <= start_minute AND start_minute < end_minute AND end_minute <= 1440",
            name="ck_court_price_rules_window",
        ),
        sa.CheckConstraint("price_paise >= 0", name="ck_court_price_rules_price"),
        sa.CheckConstraint(
            "weekday BETWEEN 0 AND 6", name="ck_court_price_rules_weekday"
        ),
        sa.ForeignKeyConstraint(["court_id"], ["courts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Keep btree_gist available to other schemas that may use the extension.
    op.drop_table("court_price_rules")
    op.drop_table("courts")
    op.drop_table("venues")
    op.drop_table("refresh_sessions")
    op.drop_table("users")
