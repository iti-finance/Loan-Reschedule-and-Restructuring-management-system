"""Index proposals by creation time: the dashboard and the Proposals list filter on it.

Revision ID: 0013_dashboard_indexes
Revises: 0012_india_states
Create Date: 2026-12-04
"""
from alembic import op

revision = "0013_dashboard_indexes"
down_revision = "0012_india_states"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A fresh database already has it: 0001 builds the baseline from the current models, which declare it.
    op.create_index("ix_sim_created_at", "simulations", ["created_at"], if_not_exists=True)


def downgrade() -> None:
    op.drop_index("ix_sim_created_at", table_name="simulations")
