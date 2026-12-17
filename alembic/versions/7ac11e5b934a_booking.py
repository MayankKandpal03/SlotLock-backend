"""Add venues, immutable rule versions, hold receipts and exclusive bookings."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "7ac11e5b934a"
down_revision = "0020de942548"
branch_labels = None
depends_on = None


def _slot_columns():
    return (
        sa.Column("venue_id", sa.Integer, nullable=False),
        sa.Column("court_id", sa.Integer, nullable=False),
        sa.Column("during", pg.TSTZRANGE, nullable=False),
        sa.Column("rule_version", sa.Integer, nullable=False),
        sa.Column("price_paise", sa.Integer, nullable=False),
        sa.ForeignKeyConstraint(
            ["venue_id", "court_id"], ["courts.venue_id", "courts.id"]
        ),
        sa.ForeignKeyConstraint(
            ["venue_id", "rule_version"], ["rulesets.venue_id", "rulesets.version"]
        ),
        sa.CheckConstraint("price_paise >= 0"),
        sa.CheckConstraint(
            "NOT isempty(during) AND lower_inc(during) AND NOT upper_inc(during) "
            "AND NOT lower_inf(during) AND NOT upper_inf(during)"
        ),
    )


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_table(
        "venues",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("owner_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("address", sa.String(300), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("owner_id", "name", "address", name="uq_owner_venue"),
    )
    op.create_index("ix_venues_page", "venues", ["created_at", "id"])
    op.create_table(
        "courts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("venue_id", sa.Integer, sa.ForeignKey("venues.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("sport", sa.String(50), nullable=False),
        sa.Column("slot_minutes", sa.Integer, nullable=False),
        sa.Column("opens_at", sa.Time, nullable=False),
        sa.Column("closes_at", sa.Time, nullable=False),
        sa.UniqueConstraint("venue_id", "name", name="uq_court_name"),
        sa.UniqueConstraint("venue_id", "id", name="uq_venue_court"),
        sa.CheckConstraint("slot_minutes BETWEEN 1 AND 1439", name="court_slot_length"),
        sa.CheckConstraint("opens_at < closes_at", name="court_hours"),
    )
    op.create_table(
        "venue_staff",
        sa.Column("venue_id", sa.Integer, sa.ForeignKey("venues.id"), primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "uq_staff_venue",
        "venue_staff",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("accepted_at IS NOT NULL"),
    )
    op.create_table(
        "rulesets",
        sa.Column("venue_id", sa.Integer, sa.ForeignKey("venues.id"), primary_key=True),
        sa.Column("version", sa.Integer, primary_key=True),
        sa.Column("body", pg.JSONB, nullable=False),
        sa.Column(
            "published_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False
        ),
        sa.Column(
            "published_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("version > 0", name="rules_version"),
    )
    op.create_table(
        "hold_receipts",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        *_slot_columns(),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_hold_receipts_expires_at", "hold_receipts", ["expires_at"])
    op.create_table(
        "bookings",
        sa.Column("id", sa.Integer, primary_key=True),
        *_slot_columns(),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id")),
        sa.Column("customer_name", sa.String(100)),
        sa.Column("customer_phone", sa.String(16)),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("channel", sa.String(10), nullable=False),
        sa.Column("refund_paise", sa.Integer),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("cancelled_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "(channel = 'app' AND user_id IS NOT NULL AND customer_name IS NULL AND customer_phone IS NULL) OR "
            "(channel IN ('walkin', 'call', 'whatsapp') AND user_id IS NULL AND customer_name IS NOT NULL AND customer_phone IS NOT NULL)",
            name="booking_customer",
        ),
        sa.CheckConstraint(
            "(status = 'CONFIRMED' AND cancelled_at IS NULL AND refund_paise IS NULL) OR "
            "(status = 'CANCELLED' AND cancelled_at IS NOT NULL AND refund_paise IS NOT NULL AND refund_paise BETWEEN 0 AND price_paise)",
            name="booking_refund",
        ),
    )
    op.execute(
        "ALTER TABLE bookings ADD CONSTRAINT no_overlap "
        "EXCLUDE USING gist (court_id WITH =, during WITH &&) WHERE (status = 'CONFIRMED')"
    )
    op.create_index("ix_booking_user_page", "bookings", ["user_id", "created_at", "id"])
    op.create_index(
        "ix_booking_venue_page", "bookings", ["venue_id", "created_at", "id"]
    )
    op.create_table(
        "idempotency_keys",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("response_code", sa.Integer, nullable=False),
        sa.Column("response_body", pg.JSONB, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    for table in (
        "idempotency_keys",
        "bookings",
        "hold_receipts",
        "rulesets",
        "venue_staff",
        "courts",
        "venues",
    ):
        op.drop_table(table)
    # btree_gist may also be used by unrelated tables.
