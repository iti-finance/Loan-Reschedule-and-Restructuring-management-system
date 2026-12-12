"""PTC (Pass Through Certificate) flag on loan accounts, carried by the bulk loan upload.

Revision ID: 0006_loan_ptc_flag
Revises: 0005_emi_counts_decimal
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0006_loan_ptc_flag"
down_revision = "0005_emi_counts_decimal"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("loan_accounts")}


def upgrade() -> None:
    # The 0001 baseline builds tables from the current models, so a fresh database already has the column.
    if "ptc_flag" not in _columns():
        op.add_column("loan_accounts", sa.Column("ptc_flag", sa.String(10), nullable=True))


def downgrade() -> None:
    if "ptc_flag" in _columns():
        op.drop_column("loan_accounts", "ptc_flag")
