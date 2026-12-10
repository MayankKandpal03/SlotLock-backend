"""Store venue maps and require visible venue and court names."""
from alembic import op
import sqlalchemy as sa

revision = "7e23ad4b831f"
down_revision = "46b7c7ef38f2"
branch_labels = None
depends_on = None

VISIBLE = (
    r"[^\u0009-\u000D\u001C-\u0020\u0085\u00A0\u1680"
    r"\u2000-\u200A\u2028\u2029\u202F\u205F\u3000]"
)


def upgrade() -> None:
    for table in ("venues", "courts"):
        # PostgreSQL validates existing rows before removing the weaker check.
        op.create_check_constraint(f"ck_{table}_visible_name", table, f"name ~ '{VISIBLE}'")
        op.drop_constraint(f"ck_{table}_name", table, type_="check")
        op.execute(f"ALTER TABLE {table} RENAME CONSTRAINT ck_{table}_visible_name TO ck_{table}_name")
    op.add_column("venues", sa.Column("maps_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("venues", "maps_url")
    for table in ("venues", "courts"):
        op.drop_constraint(f"ck_{table}_name", table, type_="check")
        op.create_check_constraint(f"ck_{table}_name", table, "btrim(name) <> ''")
