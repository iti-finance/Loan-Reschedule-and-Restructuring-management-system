"""State master, maintained under Settings.

Branches keep the state name as text; this table is the list administrators maintain and
that scheme eligibility picks from. It is filled from the states already on branches.

Revision ID: 0008_state_master
Revises: 0007_loan_delete_permission
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0008_state_master"
down_revision = "0007_loan_delete_permission"
branch_labels = None
depends_on = None


def _has_table() -> bool:
    return sa.inspect(op.get_bind()).has_table("states")


def upgrade() -> None:
    # The 0001 baseline builds tables from the current models, so a fresh database already has the table.
    if not _has_table():
        op.create_table(
            "states",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("name", sa.String(60), nullable=False, unique=True),
            sa.Column("code", sa.String(10), nullable=True, unique=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("is_deleted", sa.Boolean, server_default=sa.false(), nullable=False),
        )
        op.create_index("ix_states_is_deleted", "states", ["is_deleted"])
    # One row per state ignoring case (MAHARASHTRA = Maharashtra); 0009 picks the best spelling.
    op.execute("""
        INSERT INTO states (name)
        SELECT MIN(TRIM(b.state)) FROM branches b
        WHERE TRIM(COALESCE(b.state, '')) <> ''
          AND NOT EXISTS (SELECT 1 FROM states s WHERE LOWER(s.name) = LOWER(TRIM(b.state)))
        GROUP BY LOWER(TRIM(b.state))
    """)


def downgrade() -> None:
    if _has_table():
        op.drop_table("states")
