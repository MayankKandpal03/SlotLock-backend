"""Court sports and availability

Revision ID: 4d80d0a9a555
Revises: b5997fc8db01
Create Date: 2026-12-06 04:55:40.398622

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "4d80d0a9a555"
down_revision: Union[str, Sequence[str], None] = "b5997fc8db01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "venue_weekday_hours",
        sa.Column("venue_id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("opens_at", sa.Time(), nullable=True),
        sa.Column("closes_at", sa.Time(), nullable=True),
        sa.CheckConstraint(
            "(opens_at IS NULL) = (closes_at IS NULL)",
            name="ck_venue_weekday_hours_time_pair",
        ),
        sa.CheckConstraint(
            "weekday BETWEEN 0 AND 6", name="ck_venue_weekday_hours_weekday"
        ),
        sa.ForeignKeyConstraint(["venue_id"], ["venues.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("venue_id", "weekday"),
    )
    op.create_table(
        "closures",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("venue_id", sa.Integer(), nullable=True),
        sa.Column("court_id", sa.Integer(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(venue_id IS NULL) <> (court_id IS NULL)", name="ck_closures_one_target"
        ),
        sa.CheckConstraint("starts_at < ends_at", name="ck_closures_interval"),
        sa.ForeignKeyConstraint(["court_id"], ["courts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["venue_id"], ["venues.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "court_sports",
        sa.Column("court_id", sa.Integer(), nullable=False),
        sa.Column("sport", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "sport = lower(sport) AND sport ~ '^[^[:space:]]+( [^[:space:]]+)*$'",
            name="ck_court_sports_sport",
        ),
        sa.ForeignKeyConstraint(["court_id"], ["courts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("court_id", "sport"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("court_sports")
    op.drop_table("closures")
    op.drop_table("venue_weekday_hours")
