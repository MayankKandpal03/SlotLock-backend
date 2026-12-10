"""Account status and audit

Revision ID: 46b7c7ef38f2
Revises: 4d80d0a9a555
Create Date: 2026-12-06 05:03:19.034432

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "46b7c7ef38f2"
down_revision: Union[str, Sequence[str], None] = "4d80d0a9a555"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "users",
        sa.Column(
            "status", sa.String(length=16), server_default="active", nullable=False
        ),
    )
    op.create_check_constraint(
        "ck_users_status", "users", "status IN ('active', 'suspended')"
    )
    op.create_table(
        "account_status_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "reason ~ '[^\\u0009-\\u000D\\u001C-\\u0020\\u0085\\u00A0\\u1680\\u2000-\\u200A\\u2028\\u2029\\u202F\\u205F\\u3000]'",
            name="ck_account_status_events_reason",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'suspended')", name="ck_account_status_events_status"
        ),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Remove account status and its audit history."""
    op.drop_table("account_status_events")
    op.drop_constraint("ck_users_status", "users", type_="check")
    op.drop_column("users", "status")
