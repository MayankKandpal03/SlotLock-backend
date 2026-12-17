"""Remember whether the holder was booking as a customer."""

import sqlalchemy as sa

from alembic import op

revision = "3e60c2bbcf81"
down_revision = "81b5742f73c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("hold_receipts", sa.Column("is_personal", sa.Boolean()))
    # Existing five-minute receipts have no role history. Use the current role.
    op.execute(
        "UPDATE hold_receipts AS h SET is_personal = (u.role = 'user') "
        "FROM users AS u WHERE u.id = h.user_id"
    )
    op.alter_column("hold_receipts", "is_personal", nullable=False)


def downgrade() -> None:
    op.drop_column("hold_receipts", "is_personal")
