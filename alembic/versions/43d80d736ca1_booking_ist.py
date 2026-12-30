"""Keep slot instants and standardize venue schedules to Indian Standard Time."""

from alembic import op

revision = "43d80d736ca1"
down_revision = "3e60c2bbcf81"
branch_labels = depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE venues SET timezone = 'Asia/Kolkata' WHERE timezone <> 'Asia/Kolkata'"
    )
    op.create_check_constraint("venue_ist", "venues", "timezone = 'Asia/Kolkata'")
    for field in ("court", "user"):
        op.create_index(
            f"ix_hold_{field}_expiry", "hold_receipts", [f"{field}_id", "expires_at"]
        )


def downgrade() -> None:
    # The former timezone labels cannot be inferred from the stored instants.
    op.drop_constraint("venue_ist", "venues", type_="check")
    for field in ("court", "user"):
        op.drop_index(f"ix_hold_{field}_expiry", table_name="hold_receipts")
