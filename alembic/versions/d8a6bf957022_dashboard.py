"""Preserve ownership and booking history while retiring courts and venues."""

import sqlalchemy as sa

from alembic import op

revision = "d8a6bf957022"
down_revision = "43d80d736ca1"
branch_labels = depends_on = None

names = (
    ("venues", "uq_owner_venue", ["owner_id", "name", "address"]),
    ("courts", "uq_court_name", ["venue_id", "name"]),
)


def upgrade() -> None:
    for table, constraint, keys in names:
        op.add_column(table, sa.Column("archived_at", sa.DateTime(timezone=True)))
        op.drop_constraint(constraint, table, type_="unique")
        op.create_index(
            constraint,
            table,
            keys,
            unique=True,
            postgresql_where=sa.text("archived_at IS NULL"),
        )
    op.create_table(
        "closures",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("venue_id", sa.Integer(), sa.ForeignKey("venues.id"), nullable=False),
        sa.Column("court_id", sa.Integer()),
        sa.Column("start", sa.DateTime(timezone=True)),
        sa.Column("end", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["venue_id", "court_id"], ["courts.venue_id", "courts.id"]
        ),
        sa.CheckConstraint(
            '(start IS NULL AND "end" IS NULL) OR (start IS NOT NULL AND "end" IS NOT NULL AND start < "end")',
            name="closure_bounds",
        ),
    )
    op.create_index("ix_closure_venue", "closures", ["venue_id", "court_id"])


def downgrade() -> None:
    op.drop_table("closures")
    for table, constraint, keys in names:
        op.drop_index(constraint, table_name=table)
        op.create_unique_constraint(constraint, table, keys)
        op.drop_column(table, "archived_at")
