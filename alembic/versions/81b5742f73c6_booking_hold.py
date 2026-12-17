"""Keep the single-use hold identifier even after cancellation."""

import sqlalchemy as sa

from alembic import op

revision = "81b5742f73c6"
down_revision = "7ac11e5b934a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("hold_id", sa.Uuid, nullable=True))
    op.execute("UPDATE bookings SET hold_id = gen_random_uuid() WHERE hold_id IS NULL")
    op.alter_column("bookings", "hold_id", nullable=False)
    op.create_unique_constraint("uq_booking_hold", "bookings", ["hold_id"])


def downgrade() -> None:
    op.drop_column("bookings", "hold_id")
